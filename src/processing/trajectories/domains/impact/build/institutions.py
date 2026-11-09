"""Visão da instituição (PP2): a view do recebedor (quem recebeu o pagamento: laboratório, clínica, hospital,
sociedade civil...) -> itens no mesmo formato dos procedimentos do custo (providers.READ_COLUMNS).

Medido no bucket 0 (2015-01 a 2025-06): no recebedor, 100% do custo tem prestador e é de instituições; no
executante, 73% é de médicos (repetiria a visão do profissional). O recebedor não traz o honorário pago
direto ao médico cooperado: cobre só ~26% do custo do requisitante, então as duas visões não somam o mesmo
total.

Tem quantidade: custo = vlr_unid_proced x qtd_producao_item, com o sinal (estorno = quantidade negativa, e
entra somado com o sinal). Vazio quando o valor é -1 (sem valor). Como no custo, só cai a linha repetida
idêntica na view."""
import pandas as pd

from trajectories.core.build.quality import clear_placeholders, ints
from trajectories.core.build.rows import Labeler, RowCleaner, column
from trajectories.domains.impact.build.providers import READ_COLUMNS

SOURCE_COLUMNS = ["id_pessoa_cliente", "id_solic", "dat_atendimento", "cod_prod_med", "dsc_prod_med",
                  "dsc_tipo_prod_med", "qtd_producao_item", "vlr_unid_proced", "cod_tipo_registro",
                  "dsc_tipo_local_atend", "id_pessoa_prestador_receb", "nom_especialidade_prestador_receb",
                  "dsc_tipo_prestador_receb"]
TEXTS = ["cod_prod_med", "dsc_prod_med", "dsc_tipo_prod_med", "dsc_tipo_local_atend",
         "nom_especialidade_prestador_receb", "dsc_tipo_prestador_receb"]


class InstitutionRowBuilder:
    """Linhas brutas de 1 competência do recebedor -> itens (todos os pacientes)."""

    def __init__(self, cfg, report):
        self.report = report
        self.cleaner = RowCleaner(cfg, report)
        self.labeler = Labeler(cfg)
        self.types = {t.upper() for t in cfg.item_types}

    def build(self, raw):
        r = self.report
        df, pid, date = self.cleaner.clean(raw)
        txt = clear_placeholders(df[[c for c in TEXTS if c in df.columns]])
        proc, kind, spec = (column(txt, "dsc_prod_med"), column(txt, "dsc_tipo_prod_med"),
                            column(txt, "nom_especialidade_prestador_receb"))
        if self.types:
            keep = kind.fillna("").str.upper().isin(self.types).to_numpy(dtype=bool)
            r.add("descartado_tipo_item", (~keep).sum())
            df, txt, pid, date, proc, kind, spec = (x[keep] for x in (df, txt, pid, date, proc, kind, spec))

        value = pd.to_numeric(column(df, "vlr_unid_proced"), errors="coerce")
        qty = pd.to_numeric(column(df, "qtd_producao_item"), errors="coerce")
        out = pd.DataFrame({
            "id_pessoa": pid,
            "data": date,
            "cod_prod_med": column(txt, "cod_prod_med").astype("string"),
            "procedimento": proc.astype("string"),
            "tipo": kind.astype("string"),
            "rotulo": self.labeler.label(proc, kind, spec),
            "custo": value.where(value > 0) * qty,                     # com o sinal: estorno é negativo
            "local_atendimento": column(txt, "dsc_tipo_local_atend").astype("string"),
            "id_prestador": ints(column(df, "id_pessoa_prestador_receb")),
            "especialidade": spec.astype("string"),
            "tipo_prestador": column(txt, "dsc_tipo_prestador_receb").astype("string"),
        }).reset_index(drop=True)
        r.add("itens_gerados", len(out))
        r.add("itens_sem_valor", int(out["custo"].isna().sum()))
        r.add("itens_quantidade_negativa", int((qty < 0).sum()))
        return out[READ_COLUMNS]
