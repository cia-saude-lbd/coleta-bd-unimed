"""A quantidade de medicamento e material, da view executante. O requisitante (de onde vem o custo) não tem
quantidade; a executante tem (`qtd_producao_item`). As duas ligam pela solicitação + código do item
(id_solic, cod_prod_med): medido na base inteira (scripts/medir_ligacao_req_exe.py), com id_solic > 0 o
item do requisitante acha o par na executante em 100% dos medicamentos e materiais, com o mesmo paciente.

Lê a executante mês a mês (retomável: o mês pronto tem um marcador em _meses/) e grava em
<custos>/imputacao/:
- quantidades/bucket=BB/YYYY-MM.parquet: a quantidade somada por id_solic + código (estorno = quantidade
  negativa, entra com o sinal), no bucket do paciente (o mesmo dos procedimentos);
- por_codigo/YYYY-MM.parquet: por código, as linhas com quantidade > 0 e quantas têm 5 ou mais (para achar
  os códigos cobrados em fração: imputation.py);
- sem_solicitacao/YYYY-MM.parquet: as linhas SEM solicitação (id_solic <= 0, ~0,8% da executante). Não têm
  como ligar e ficam FORA do custo (decisão: para não duplicar o consumo que talvez já esteja no
  requisitante). São só contadas, para o manifesto dizer quanto ficou de fora.
A limpeza das linhas é a do custo (RowCleaner): cai a linha repetida idêntica, o paciente -1 e a data fora
do período."""
import json
import shutil

import pandas as pd

from trajectories.core.build.quality import QualityReport, clear_placeholders, ints
from trajectories.core.build.rows import RowCleaner, column
from trajectories.core.log import log

VIEW = "executante"
ITEM_TYPES = ("MEDICAMENTO", "MATERIAL")
FOLDER = "imputacao"
# as colunas lidas: as da ligação e as que separam duas linhas de verdade (a linha idêntica cai)
SOURCE_COLUMNS = ["id_pessoa_cliente", "id_solic", "dat_atendimento", "cod_prod_med", "dsc_prod_med",
                  "dsc_tipo_prod_med", "qtd_producao_item", "vlr_unid_proced", "cod_tipo_registro",
                  "dsc_tipo_local_atend", "id_pessoa_prestador", "cod_grau_particip"]
KEY = ["id_solic", "cod_prod_med"]
QUANTITY_COLUMNS = [*KEY, "tipo", "qtd", "n_linhas"]
UNLINKED_COLUMNS = ["tipo", "cod_prod_med", "mes", "qtd", "n_linhas"]
FRACTION_QTY = 5                    # quantidade por linha a partir da qual o código parece cobrado em fração
PER_CODE_COLUMNS = ["cod_prod_med", "tipo", "n_linhas", "n_linhas_qtd_alta"]


class QuantityBuilder:
    """Linhas brutas de 1 competência da executante -> (com solicitação, sem solicitação, por código), só
    medicamento e material."""

    def __init__(self, cfg, report):
        self.report = report
        self.cleaner = RowCleaner(cfg, report)

    def build(self, raw):
        r = self.report
        df, pid, date = self.cleaner.clean(raw)
        txt = clear_placeholders(df[[c for c in ("cod_prod_med", "dsc_tipo_prod_med") if c in df.columns]])
        kind = column(txt, "dsc_tipo_prod_med").fillna("").str.upper()
        keep = kind.isin(ITEM_TYPES).to_numpy(dtype=bool)
        r.add("executante_outros_tipos", int((~keep).sum()))
        df, txt, pid, date, kind = (x[keep] for x in (df, txt, pid, date, kind))

        request = ints(column(df, "id_solic"))
        qty = pd.to_numeric(column(df, "qtd_producao_item"), errors="coerce").fillna(0.0)
        t = pd.DataFrame({
            "id_pessoa": pid.to_numpy(),
            "id_solic": request.to_numpy(),
            "cod_prod_med": column(txt, "cod_prod_med").astype("string").to_numpy(),
            "tipo": kind.astype("string").to_numpy(),
            "mes": date.dt.to_period("M").dt.start_time.to_numpy(),
            "qtd": qty.to_numpy(dtype="float64"),
        })
        with_request = t["id_solic"].fillna(0).gt(0).to_numpy(dtype=bool)
        r.add("executante_med_mat_linhas", len(t))
        r.add("executante_med_mat_sem_solicitacao", int((~with_request).sum()))
        r.add("executante_quantidade_negativa", int((t["qtd"] < 0).sum()))

        linked = (t[with_request].groupby(["id_pessoa", *KEY], dropna=False)
                  .agg(tipo=("tipo", "first"), qtd=("qtd", "sum"), n_linhas=("qtd", "size")).reset_index())
        unlinked = (t[~with_request].groupby(["tipo", "cod_prod_med", "mes"], dropna=False)
                    .agg(qtd=("qtd", "sum"), n_linhas=("qtd", "size")).reset_index())
        positive = t[t["qtd"] > 0].assign(alta=lambda d: d["qtd"] >= FRACTION_QTY)
        per_code = (positive.groupby(["cod_prod_med", "tipo"], dropna=False)
                    .agg(n_linhas=("alta", "size"), n_linhas_qtd_alta=("alta", "sum")).reset_index())
        return linked, unlinked[UNLINKED_COLUMNS], per_code[PER_CODE_COLUMNS]


class QuantityStore:
    """As quantidades da executante gravadas em <custos>/imputacao/."""

    def __init__(self, root):
        self.root = root / FOLDER

    @property
    def months_dir(self):
        return self.root / "_meses"

    def bucket_dir(self, b):
        return self.root / "quantidades" / f"bucket={int(b):02d}"

    @property
    def unlinked_dir(self):
        return self.root / "sem_solicitacao"

    @property
    def per_code_dir(self):
        return self.root / "por_codigo"

    @property
    def manifest(self):
        return self.root / "manifesto.json"

    def ready_months(self):
        return sorted(p.stem for p in self.months_dir.glob("*.json"))

    def write(self, source, cfg, redo=False):
        """Lê as competências da executante do período (o mesmo do custo, com o ano seguinte do faturamento
        tardio) que ainda não estão prontas. redo=True apaga e relê todas. Devolve o relatório somado."""
        if redo:
            for folder in (self.months_dir, self.unlinked_dir, self.per_code_dir, self.root / "quantidades"):
                shutil.rmtree(folder, ignore_errors=True)
        start, end = cfg.start_date[:7], f"{int(cfg.end_date[:4]) + 1}-12"
        months = [m for m in source.months(VIEW) if start <= m <= end]
        if not months:
            raise RuntimeError(f"No billing month of '{VIEW}' in {source.base} for the configured period.")
        self.months_dir.mkdir(parents=True, exist_ok=True)
        self.unlinked_dir.mkdir(parents=True, exist_ok=True)
        self.per_code_dir.mkdir(parents=True, exist_ok=True)
        for i, ym in enumerate(months, 1):
            marker = self.months_dir / f"{ym}.json"
            if marker.exists():
                if not (self.per_code_dir / f"{ym}.parquet").exists():
                    raise RuntimeError(f"{ym} was read by an older version (no por_codigo/): run with "
                                       "--redo-quantities.")
                continue
            report = QualityReport()
            raw = source.read_month(VIEW, ym, SOURCE_COLUMNS)
            linked, unlinked, per_code = QuantityBuilder(cfg, report).build(raw)
            del raw
            for b, part in linked.groupby(linked["id_pessoa"] % cfg.n_buckets):
                folder = self.bucket_dir(b)
                folder.mkdir(parents=True, exist_ok=True)
                part.drop(columns="id_pessoa").to_parquet(folder / f"{ym}.parquet", index=False)
            unlinked.to_parquet(self.unlinked_dir / f"{ym}.parquet", index=False)
            per_code.to_parquet(self.per_code_dir / f"{ym}.parquet", index=False)
            report.save(marker)
            log(f"executante quantities {ym} ({i}/{len(months)}): {len(linked):,} items")
        total = QualityReport()
        for m in self.ready_months():
            for k, v in QualityReport.load(self.months_dir / f"{m}.json").counts.items():
                total.add(k, v)
        return total

    def bucket(self, b):
        """A quantidade de cada item (id_solic + código) do bucket, somada em todas as competências."""
        files = sorted(self.bucket_dir(b).glob("*.parquet"))
        if not files:
            return pd.DataFrame({"id_solic": pd.Series(dtype="Int64"), "cod_prod_med": pd.Series(dtype="string"),
                                 "tipo": pd.Series(dtype="string"), "qtd": pd.Series(dtype="float64"),
                                 "n_linhas": pd.Series(dtype="int64")})
        q = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        return (q.groupby(KEY, dropna=False).agg(tipo=("tipo", "first"), qtd=("qtd", "sum"),
                                                 n_linhas=("n_linhas", "sum"))
                .reset_index()[QUANTITY_COLUMNS])

    def unlinked(self):
        """As linhas sem solicitação de todas as competências (por tipo, código e mês)."""
        files = sorted(self.unlinked_dir.glob("*.parquet"))
        if not files:
            return pd.DataFrame(columns=UNLINKED_COLUMNS)
        return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)

    def per_code(self):
        """Por código, em todas as competências: as linhas com quantidade > 0 e quantas têm FRACTION_QTY ou
        mais. A mediana da quantidade por linha é >= FRACTION_QTY quando são metade ou mais."""
        files = sorted(self.per_code_dir.glob("*.parquet"))
        if not files:
            return pd.DataFrame(columns=PER_CODE_COLUMNS)
        d = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        return d.groupby(["cod_prod_med", "tipo"], dropna=False)[["n_linhas", "n_linhas_qtd_alta"]].sum().reset_index()

    def save_manifest(self, manifest):
        self.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
