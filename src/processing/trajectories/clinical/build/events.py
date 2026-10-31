"""Clinical: rows of the requisitante view -> labelled and deduplicated clinical events. Every
drop and duplicate is counted in the QualityReport (qualidade.json)."""
import pandas as pd

from trajectories.config.storage import EVENT_COLUMNS, EVENT_SUMMARY_COLUMNS, KEY
from trajectories.core.build.quality import clear_placeholders, ints
from trajectories.core.build.rows import Labeler, RowCleaner, column as _col

SOURCE_COLUMNS = ["id_pessoa_cliente", "id_solic", "dat_atendimento", "cod_prod_med",
                  "dsc_prod_med", "dsc_tipo_prod_med", "nom_especialidade_prestador_req",
                  "dsc_tipo_atendimento", "vlr_unid_proced", "id_pessoa_prestador_req",
                  "cod_tipo_registro"]


class EventBuilder:
    def __init__(self, cfg, report):
        self.cfg = cfg
        self.report = report
        self.labeler = Labeler(cfg)
        self.cleaner = RowCleaner(cfg, report)
        self.types = {t.upper() for t in cfg.item_types}

    def build(self, raw, billing_month):
        r = self.report
        df, pid, date = self.cleaner.clean(raw)

        txt = clear_placeholders(df[[c for c in ("dsc_prod_med", "dsc_tipo_prod_med",
                                                 "nom_especialidade_prestador_req",
                                                 "dsc_tipo_atendimento", "cod_tipo_registro",
                                                 "cod_prod_med") if c in df.columns]])
        proc, kind, spec = (_col(txt, "dsc_prod_med"), _col(txt, "dsc_tipo_prod_med"),
                            _col(txt, "nom_especialidade_prestador_req"))
        onco = self.labeler.oncological(proc, spec)

        keep = (kind.fillna("").str.upper().isin(self.types) | onco).to_numpy(dtype=bool)
        r.add("descartado_item_nao_clinico", (~keep).sum())

        value = pd.to_numeric(_col(df, "vlr_unid_proced"), errors="coerce")
        request = ints(_col(df, "id_solic"))
        ev = pd.DataFrame({
            "id_pessoa": pid,
            "data": date,
            "id_solic": request.where(request > 0),                   # -1 = no request
            "cod_prod_med": _col(txt, "cod_prod_med").astype("string"),
            "procedimento": proc.astype("string"),
            "tipo": kind.astype("string"),
            "especialidade": spec.astype("string"),
            "tipo_atendimento": _col(txt, "dsc_tipo_atendimento").astype("string"),
            "rotulo": self.labeler.label(proc, kind, spec),
            "oncologico": onco,
            "valor_unitario": value.where(value > 0),                 # -1 = not informed
            "id_prestador": ints(_col(df, "id_pessoa_prestador_req")),
            "tipo_registro": _col(txt, "cod_tipo_registro").astype("string"),
            "competencia_mes": str(billing_month),
        })[keep].reset_index(drop=True)

        n_rows = ev.groupby(KEY, dropna=False)["id_pessoa"].transform("size")
        repeated = ev.duplicated(KEY, keep="first")
        ev["n_linhas"] = n_rows.astype("int64")
        ev = ev[~repeated.to_numpy()]
        r.add("dup_eventos_colapsados", int(repeated.sum()))
        r.add("eventos_gerados", len(ev))
        return ev[EVENT_COLUMNS].reset_index(drop=True)


def dedup_across_billing_months(ev, report):
    """Same event billed in more than one billing month: the 1st one stays."""
    ev = ev.sort_values(["competencia_mes"], kind="stable")
    repeated = ev.duplicated(KEY, keep="first")
    report.add("dup_entre_competencias", int(repeated.sum()))
    return ev[~repeated.to_numpy()].sort_values(["id_pessoa", "data", "rotulo"], kind="stable")


def summary_per_patient(ev):
    if ev.empty:
        return pd.DataFrame(columns=EVENT_SUMMARY_COLUMNS)
    g = ev.groupby("id_pessoa")
    res = pd.DataFrame({
        "n_eventos": g.size(),
        "n_dias_com_evento": g["data"].nunique(),
        "primeiro_evento": g["data"].min(),
        "ultimo_evento": g["data"].max(),
        "valor_total": g["valor_unitario"].sum(min_count=1),
    })
    onco = (ev[ev["oncologico"]].sort_values(["id_pessoa", "data"], kind="stable")
            .drop_duplicates("id_pessoa").set_index("id_pessoa"))
    res["primeiro_onco_data"] = onco["data"]
    res["primeiro_onco_evento"] = onco["rotulo"]
    return res.reset_index()
