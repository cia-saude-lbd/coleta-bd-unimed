"""Custo: linhas da view do requisitante (a mesma view dos eventos clínicos) -> procedimentos com
seu custo. Diferente dos eventos, todo item entra e cada linha fica como veio (sem colapsar
repetições nem refaturamentos: para custo, toda cobrança conta). Só cai a linha repetida idêntica na
view. Todo descarte é contado em qualidade.json.

O requisitante não tem quantidade: cada linha é um item, então custo_tabela = vlr_unid_proced da linha
(vazio quando a view traz -1, o que sempre acontece com material, medicamento, taxa e
diária) e custo = custo_tabela corrigido pela inflação do mês (inflation.py)."""
import pandas as pd

from trajectories.config.storage import PROCEDURE_COLUMNS, PROCEDURE_SUMMARY_COLUMNS
from trajectories.core.build.cancer import norm_cid
from trajectories.core.build.quality import clear_placeholders, ints
from trajectories.core.build.rows import Labeler, RowCleaner, column
from trajectories.core.build.categories import add_category
from trajectories.domains.cost.build.inflation import add_inflation, inflation_table

SOURCE_COLUMNS = ["id_pessoa_cliente", "id_solic", "dat_atendimento", "cod_prod_med", "dsc_prod_med",
                  "dsc_tipo_prod_med", "vlr_unid_proced", "dsc_tipo_atendimento", "dsc_tipo_local_atend",
                  "cod_tipo_registro", "id_diag_cid", "id_pessoa_prestador_req", "nom_especialidade_prestador_req",
                  "dsc_tipo_prestador_req"]
TEXTS = ["cod_prod_med", "dsc_prod_med", "dsc_tipo_prod_med", "dsc_tipo_atendimento", "dsc_tipo_local_atend",
         "cod_tipo_registro", "nom_especialidade_prestador_req", "dsc_tipo_prestador_req"]


class ProcedureBuilder:
    def __init__(self, cfg, report):
        self.report = report
        self.cleaner = RowCleaner(cfg, report)
        self.labeler = Labeler(cfg)
        self.types = {t.upper() for t in cfg.item_types}
        self.categories = cfg.label_categories
        self.inflation = inflation_table(cfg.inflation_index, cfg.inflation_base_month)

    def build(self, raw, billing_month):
        r = self.report
        df, pid, date = self.cleaner.clean(raw)
        txt = clear_placeholders(df[[c for c in TEXTS if c in df.columns]])
        proc, kind, spec = (column(txt, "dsc_prod_med"), column(txt, "dsc_tipo_prod_med"),
                            column(txt, "nom_especialidade_prestador_req"))

        if self.types:
            keep = kind.fillna("").str.upper().isin(self.types).to_numpy(dtype=bool)
            r.add("descartado_tipo_item", (~keep).sum())
            df, txt, pid, date, proc, kind, spec = (x[keep] for x in (df, txt, pid, date, proc, kind, spec))

        value = pd.to_numeric(column(df, "vlr_unid_proced"), errors="coerce")
        request = ints(column(df, "id_solic"))
        out = pd.DataFrame({
            "id_pessoa": pid,
            "data": date,
            "id_solic": request.where(request > 0),
            "cod_prod_med": column(txt, "cod_prod_med").astype("string"),
            "procedimento": proc.astype("string"),
            "tipo": kind.astype("string"),
            "rotulo": self.labeler.label(proc, kind, spec),
            "oncologico": self.labeler.oncological(proc, spec),
            "custo": value.where(value > 0),                          # -1 = sem valor (não é custo zero)
            "tipo_atendimento": column(txt, "dsc_tipo_atendimento").astype("string"),
            "local_atendimento": column(txt, "dsc_tipo_local_atend").astype("string"),
            "tipo_registro": column(txt, "cod_tipo_registro").astype("string"),
            "cid": norm_cid(column(df, "id_diag_cid")),
            "id_prestador": ints(column(df, "id_pessoa_prestador_req")),
            "especialidade": spec.astype("string"),
            "tipo_prestador": column(txt, "dsc_tipo_prestador_req").astype("string"),
            "competencia_mes": str(billing_month),
        }).reset_index(drop=True)
        r.add("procedimentos_gerados", len(out))
        r.add("procedimentos_sem_valor", int(out["custo"].isna().sum()))
        return add_inflation(add_category(out, self.categories), self.inflation)[PROCEDURE_COLUMNS]


def sort_items(items):
    return items.sort_values(["id_pessoa", "data", "rotulo"], kind="stable").reset_index(drop=True)


def summary_per_patient(items):
    if items.empty:
        return pd.DataFrame(columns=PROCEDURE_SUMMARY_COLUMNS)
    g = items.groupby("id_pessoa")
    res = pd.DataFrame({
        "n_procedimentos": g.size(),
        "n_dias_com_procedimento": g["data"].nunique(),
        "primeiro_procedimento": g["data"].min(),
        "ultimo_procedimento": g["data"].max(),
        "custo_total": g["custo"].sum(min_count=1),                  # só o custo conhecido
        "n_sem_valor": items["custo"].isna().groupby(items["id_pessoa"]).sum(),
    })
    onco = (items[items["oncologico"]].sort_values(["id_pessoa", "data"], kind="stable")
            .drop_duplicates("id_pessoa").set_index("id_pessoa"))
    res["primeiro_onco_data"] = onco["data"]
    res["primeiro_onco_evento"] = onco["rotulo"]
    return res.reset_index()[PROCEDURE_SUMMARY_COLUMNS]
