"""Patients table (1 row per patient), the same in both processings: summary of the rows
(events or procedures) + person, address, DRG, CID and comorbidities + cancer and sentinel
(rules and groups in cancer.py)."""
import shutil

import pandas as pd

from trajectories.config.storage import DETAIL_TABLES, DETAIL_VIEWS, ROWS_PER_BLOCK
from trajectories.core.build.cancer import (OTHER, CidCancerClassifier, DrgCancerClassifier, SentinelDetector,
                                            norm_cid)
from trajectories.core.build.comorbidities import ComorbidityBuilder
from trajectories.core.build.quality import clear_placeholders, ints


class Dimension:
    view = ""
    columns = []

    def __init__(self, source, report):
        self.source, self.report = source, report

    def read(self, columns=None):
        if not self.source.exists(self.view):
            self.report.add(f"{self.view}_ausente", 1)
            return None
        df = self.source.read_view(self.view, columns or self.columns)
        self.report.add(f"{self.view}_linhas_lidas", len(df))
        return df

    def per_person(self, df):
        df = df.copy()
        df["id_pessoa"] = ints(df["id_pessoa"])
        ok = df["id_pessoa"].notna() & (df["id_pessoa"] > 0)
        self.report.add(f"{self.view}_chave_invalida", int((~ok).sum()))
        df = df[ok.to_numpy(dtype=bool)]
        df["id_pessoa"] = df["id_pessoa"].astype("int64")
        return df

    def build(self):
        """1 row per id_pessoa, or None if the view does not exist."""
        raise NotImplementedError


RENAME = {"cod_tipo_sexo": "sexo", "dat_nascimento": "data_nascimento",
          "dsc_titularidade": "titularidade", "cod_tipo_produto": "produto",
          "dat_inclusao_cliente": "data_inclusao", "dat_exclusao_cliente": "data_exclusao",
          "ind_cliente_assistencial": "cliente_assistencial"}


class PersonDimension(Dimension):
    view = "pessoa"
    columns = ["id_pessoa"] + list(RENAME)

    def build(self):
        df = self.read()
        if df is None:
            return None
        df = self.per_person(clear_placeholders(df))
        # The view repeats the person (same contract and card) as TITULAR and as DEPENDENTE:
        # instead of picking one at random, titularidade lists all ("DEPENDENTE | TITULAR").
        holder = (df.dropna(subset=["dsc_titularidade"]).drop_duplicates(["id_pessoa", "dsc_titularidade"])
                  .sort_values(["id_pessoa", "dsc_titularidade"]).groupby("id_pessoa")["dsc_titularidade"])
        self.report.add("pessoa_titularidade_ambigua", int((holder.size() > 1).sum()))
        holder = holder.agg(" | ".join)
        df = df.sort_values("dat_inclusao_cliente", kind="stable", na_position="first")
        before = len(df)
        df = df.drop_duplicates("id_pessoa", keep="last")        # most recent enrollment
        self.report.add("pessoa_linhas_colapsadas", before - len(df))
        df["dsc_titularidade"] = df["id_pessoa"].map(holder).astype("string")
        df = df.rename(columns=RENAME)
        for c in ("data_nascimento", "data_inclusao", "data_exclusao"):
            if c in df:
                df[c] = pd.to_datetime(df[c], errors="coerce")
        return self.report.drop_columns(self.view, df, keep=("id_pessoa",))


class AddressDimension(Dimension):
    view = "endereco"
    columns = ["id_pessoa", "nom_cidade", "cod_municipio_ibge", "ind_endereco_ativo"]

    def build(self):
        df = self.read()
        if df is None:
            return None
        df = self.per_person(clear_placeholders(df))
        df["_active"] = df["ind_endereco_ativo"].eq("S")
        df = df.sort_values("_active", kind="stable").drop_duplicates("id_pessoa", keep="last")
        ibge = ints(df["cod_municipio_ibge"]).astype("string").str.zfill(7)
        out = pd.DataFrame({"id_pessoa": df["id_pessoa"],
                            "cidade": df["nom_cidade"].astype("string"),
                            "cod_municipio_ibge": ibge})
        return self.report.drop_columns(self.view, out, keep=("id_pessoa",))


class DrgDimension(Dimension):
    view = "drg"
    columns = ["id_pessoa", "dsc_drg_brasil", "dsc_drg_refinado", "qtd_dias_permanencia_real"]

    def __init__(self, source, report, classifier):
        super().__init__(source, report)
        self.classifier = classifier

    def build(self):
        df = self.read()
        if df is None:
            return None
        df = self.per_person(clear_placeholders(df, minus_one_numeric=("qtd_dias_permanencia_real",)))
        flags = self.classifier.flag(df)
        df = pd.concat([df, flags], axis=1)
        days = pd.to_numeric(df["qtd_dias_permanencia_real"], errors="coerce")
        df["_days"] = days.where(days >= 0)
        g = df.groupby("id_pessoa")
        out = pd.DataFrame({"n_internacoes_drg": g.size(),
                            "dias_internacao_total": g["_days"].sum(min_count=1)})
        mode = (df.dropna(subset=["dsc_drg_brasil"])
                .groupby(["id_pessoa", "dsc_drg_brasil"]).size().rename("n").reset_index()
                .sort_values(["id_pessoa", "n"], ascending=[True, False], kind="stable")
                .drop_duplicates("id_pessoa").set_index("id_pessoa")["dsc_drg_brasil"])
        out["drg_mais_frequente"] = mode.astype("string")
        for c in flags.columns:
            out[c] = g[c].any()
        return out.reset_index()


class CidDimension(Dimension):
    """CID (id_diag_cid) of the utilization views (cfg.cid_views), month by month and only 3 columns ->
    per patient: date of the 1st CID of each cancer (cid_<type>_data), the code of that 1st CID
    (cid_codigo) and whether there is a CID of another neoplasm, metastasis included (cid_outro_cancer)."""
    view = "cid"
    COLUMNS = ["id_pessoa_cliente", "dat_atendimento", "id_diag_cid"]

    def __init__(self, source, report, classifier, cfg):
        super().__init__(source, report)
        self.classifier, self.cfg = classifier, cfg
        self.start = pd.Timestamp(cfg.start_date)
        self.end = pd.Timestamp(cfg.end_date) + pd.Timedelta(days=1)

    def _months(self, view):
        start, end = self.cfg.start_date[:7], f"{int(self.cfg.end_date[:4]) + 1}-12"
        return [m for m in self.source.months(view) if start <= m <= end]

    def _rows_with_cid(self):
        for view in self.cfg.cid_views:
            if not self.source.exists(view) or "id_diag_cid" not in self.source.columns(view):
                self.report.add(f"cid_{view}_ausente", 1)
                continue
            for ym in self._months(view):
                df = self.source.read_month(view, ym, self.COLUMNS)
                kind = self.classifier.type(df["id_diag_cid"])
                m = kind.notna().to_numpy(dtype=bool)
                if not m.any():
                    continue
                d = pd.DataFrame({"id_pessoa": ints(df.loc[m, "id_pessoa_cliente"]),
                                  "data": pd.to_datetime(df.loc[m, "dat_atendimento"], errors="coerce").dt.normalize(),
                                  "tipo": kind[m], "cid": norm_cid(df.loc[m, "id_diag_cid"])})
                ok = d["id_pessoa"].notna() & (d["id_pessoa"] > 0) & (d["data"] >= self.start) & (d["data"] < self.end)
                yield d[ok.to_numpy(dtype=bool)]

    def build(self):
        parts = [d for d in self._rows_with_cid() if len(d)]
        if not parts:
            return None
        d = pd.concat(parts, ignore_index=True)
        d["id_pessoa"] = d["id_pessoa"].astype("int64")
        self.report.add("cid_linhas_cancer", len(d))
        first = d.sort_values(["id_pessoa", "data", "cid"], kind="stable").drop_duplicates(["id_pessoa", "tipo"])
        of_3 = first[first["tipo"] != OTHER]
        out = (of_3.pivot(index="id_pessoa", columns="tipo", values="data")
               .reindex(index=sorted(d["id_pessoa"].unique()), columns=self.classifier.types))
        out.columns = [f"cid_{t}_data" for t in out.columns]
        out["cid_codigo"] = (of_3.sort_values(["id_pessoa", "data"], kind="stable").drop_duplicates("id_pessoa")
                             .set_index("id_pessoa")["cid"])
        out["cid_outro_cancer"] = out.index.isin(d.loc[d["tipo"] == OTHER, "id_pessoa"])
        self.report.add("cid_pacientes_cancer", int(out[[c for c in out if c.endswith("_data")]].notna()
                                                    .any(axis=1).sum()))
        return out.rename_axis("id_pessoa").reset_index()


class ComorbidityDimension(Dimension):
    """The view mixes comorbidities (dsc_origem = RCS: dsc_comorbidade + dat_evento) with care
    programs (dsc_origem = CUIDADO: only codigo/atributos, no comorbidity). Only the former count."""
    view = "comorbidades"

    def _descriptor(self):
        cols = self.source.columns(self.view)
        if "dsc_comorbidade" in cols:
            return "dsc_comorbidade"
        return (next((c for c in cols if c.startswith("dsc_")), None)
                or next((c for c in cols if c.startswith("cod_")), None))

    def build(self):
        if not self.source.exists(self.view):
            self.report.add(f"{self.view}_ausente", 1)
            return None
        desc = self._descriptor()
        df = self.read(["id_pessoa"] + ([desc] if desc else []))
        if df is None or df.empty:
            self.report.add(f"{self.view}_vazia", 1)
            return None
        df = self.per_person(clear_placeholders(df))
        if not desc:
            return pd.DataFrame({"n_comorbidades": df.groupby("id_pessoa").size()}).reset_index()
        # a row without comorbidity ("NAO SE APLICA" -> null) is a care program and does not count
        com = df.dropna(subset=[desc]).astype({desc: "string"})
        self.report.add(f"{self.view}_linhas_sem_comorbidade", len(df) - len(com))
        com = com.drop_duplicates(["id_pessoa", desc]).sort_values(["id_pessoa", desc])
        g = com.groupby("id_pessoa")[desc]
        out = pd.DataFrame({"n_comorbidades": g.size(), "comorbidades": g.agg("; ".join).astype("string")})
        return out.reset_index()


class PatientBuilder:
    def __init__(self, source, cfg, report):
        self.report = report
        self.classifier = DrgCancerClassifier(cfg)
        self.dim_drg = DrgDimension(source, report, self.classifier)
        self.dim_cid = CidDimension(source, report, CidCancerClassifier(cfg), cfg)
        self.dim_others = {"pessoa": PersonDimension(source, report),
                           "endereco": AddressDimension(source, report),
                           "comorbidades": ComorbidityDimension(source, report)}

    @staticmethod
    def _base(summary, n_items, drg, cid, types):
        """Who has rows + who has a DRG or CID of one of the 3 cancers without rows (not to lose them).
        A patient with both DRG and CID enters only once."""
        base = summary.copy()
        extras = []
        if drg is not None:
            flags = [f"drg_{t}" for t in types]          # not drg_mais_frequente (text)
            extras.append(drg.loc[drg[flags].any(axis=1), ["id_pessoa"]])
        if cid is not None:
            dates = [f"cid_{t}_data" for t in types]
            extras.append(cid.loc[cid[dates].notna().any(axis=1), ["id_pessoa"]])
        for ids in extras:
            base = pd.concat([base, ids[~ids["id_pessoa"].isin(base["id_pessoa"])]], ignore_index=True)
        base["id_pessoa"] = base["id_pessoa"].astype("int64")
        base[n_items] = base[n_items].fillna(0).astype("int64")
        return base

    def _join(self, base, name, table):
        if table is None:
            return base
        base = base.merge(table, on="id_pessoa", how="left")
        missing = base[table.columns.drop("id_pessoa")].isna().all(axis=1)
        self.report.add(f"pacientes_sem_{name}", int(missing.sum()))
        return base

    def build(self, summary, n_items="n_eventos"):
        drg = self.dim_drg.build()
        cid = self.dim_cid.build()
        base = self._base(summary, n_items, drg, cid, self.classifier.types)
        base = self._join(base, "pessoa", self.dim_others["pessoa"].build())
        base = self._join(base, "endereco", self.dim_others["endereco"].build())
        base = self._join(base, "drg", drg)
        base = self._join(base, "cid", cid)
        if "cid_outro_cancer" in base:
            base["cid_outro_cancer"] = base["cid_outro_cancer"].fillna(False).astype(bool)
        base = self._join(base, "comorbidades", self.dim_others["comorbidades"].build())
        if "n_comorbidades" in base:
            base["n_comorbidades"] = base["n_comorbidades"].fillna(0).astype("int64")

        pat = SentinelDetector(self.classifier.types).apply(base)
        if "data_nascimento" in pat:
            # whole years: the birthday only counts on the day (83 years and 5 months = 83)
            birth, sent = pat["data_nascimento"], pat["sentinela_data"]
            before = (birth.dt.month > sent.dt.month) | ((birth.dt.month == sent.dt.month) & (birth.dt.day > sent.dt.day))
            pat["idade_no_sentinela"] = (sent.dt.year - birth.dt.year - before.astype(int)).astype("Int64")
        for g, n in pat["grupo"].value_counts().items():
            self.report.add(f"grupo_{g}", n)
        return pat.sort_values("id_pessoa").reset_index(drop=True)


def _detail_tables(view, df):
    """View rows -> {table name in detalhes/: table}. pessoa, endereco and drg go as they came;
    comorbidades becomes two clean tables (comorbidades and programas)."""
    return ComorbidityBuilder().tables(df) if view == "comorbidades" else {view: df}


def write_details(source, layout, n_buckets, report):
    """Detail tables of each patient, partitioned by patient (like the events), so that querying one
    patient reads only its bucket."""
    for table_name in DETAIL_TABLES:
        for b in range(n_buckets):
            shutil.rmtree(layout.detail_bucket(table_name, b), ignore_errors=True)
    for view in DETAIL_VIEWS:
        if not source.exists(view):
            continue
        for name, df in source.chunks(view):
            if df.empty or "id_pessoa" not in df:
                continue
            df = clear_placeholders(df)
            df["id_pessoa"] = ints(df["id_pessoa"])
            df = df[(df["id_pessoa"].notna() & (df["id_pessoa"] > 0)).to_numpy(dtype=bool)]
            df["id_pessoa"] = df["id_pessoa"].astype("int64")
            for table_name, table in _detail_tables(view, df).items():
                for b, part in table.groupby(table["id_pessoa"] % n_buckets):
                    folder = layout.detail_bucket(table_name, b)
                    folder.mkdir(parents=True, exist_ok=True)
                    part.sort_values("id_pessoa", kind="stable").to_parquet(
                        folder / f"{name}.parquet", index=False, row_group_size=ROWS_PER_BLOCK)
                report.add(f"detalhe_{table_name}_linhas", len(table))
