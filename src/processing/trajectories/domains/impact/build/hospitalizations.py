"""Internações: os procedimentos com local de atendimento de internação (rules.HOSPITALIZATION_LOCATIONS)
-> 1 linha por internação. Datas próximas do mesmo paciente (até HOSPITALIZATION_GAP_DAYS dias sem item
entre elas) são a mesma internação. As datas são de cobrança, não de alta: início, fim e dias são
aproximados. Nunca agrupa por id_solic (uma guia ambulatorial com UTI virava internação longa)."""
import pandas as pd

from trajectories.config.storage import HOSPITALIZATION_COLUMNS
from trajectories.core.build.quality import norm_text

SUMMARY_COLUMNS = ["id_pessoa", "paciente_internado", "primeira_internacao", "n_internacoes", "dias_internado"]


class HospitalizationBuilder:
    def __init__(self, cfg):
        self.locations = set(norm_text(pd.Series(list(cfg.hospitalization_locations))))
        self.gap = int(cfg.hospitalization_gap_days)

    def episodes(self, items):
        """items: id_pessoa, data, local_atendimento, tipo, custo -> 1 linha por internação."""
        h = items[norm_text(items["local_atendimento"]).isin(self.locations).to_numpy()]
        if h.empty:
            return pd.DataFrame(columns=HOSPITALIZATION_COLUMNS)
        h = h.assign(diaria=h["tipo"].astype("string").str.upper().eq("DIARIA").fillna(False))
        g = h.groupby(["id_pessoa", "data"])
        days = pd.DataFrame({"n_itens": g.size(), "n_diarias": g["diaria"].sum(),
                             "custo": g["custo"].sum()}).reset_index()
        days = days.sort_values(["id_pessoa", "data"], kind="stable")
        new = (days["id_pessoa"].ne(days["id_pessoa"].shift())
               | (days["data"] - days["data"].shift()).dt.days.gt(self.gap + 1))
        days["episodio"] = new.cumsum()
        e = days.groupby("episodio").agg(id_pessoa=("id_pessoa", "first"), inicio=("data", "min"),
                                         fim=("data", "max"), dias_com_item=("data", "size"),
                                         n_diarias=("n_diarias", "sum"), n_itens=("n_itens", "sum"),
                                         custo=("custo", "sum"))
        e["dias"] = (e["fim"] - e["inicio"]).dt.days + 1
        e["n_internacao"] = e.groupby("id_pessoa").cumcount() + 1
        return e.reset_index(drop=True)[HOSPITALIZATION_COLUMNS]

    @staticmethod
    def during(items, episodes):
        """True para o item feito no período de uma internação do paciente (início <= data <= fim)."""
        if episodes.empty or items.empty:
            return pd.Series(False, index=items.index)
        left = items[["id_pessoa", "data"]].reset_index().sort_values("data", kind="stable")
        right = episodes[["id_pessoa", "inicio", "fim"]].sort_values("inicio", kind="stable")
        m = pd.merge_asof(left, right, left_on="data", right_on="inicio", by="id_pessoa", direction="backward")
        inside = m["fim"].notna() & (m["data"] <= m["fim"])
        return pd.Series(inside.to_numpy(), index=m["index"].to_numpy()).reindex(items.index).astype(bool)

    @staticmethod
    def summary(episodes):
        """1 linha por paciente com internação: a 1ª internação (sentinela), quantas e quantos dias."""
        if episodes.empty:
            return pd.DataFrame(columns=SUMMARY_COLUMNS)
        g = episodes.groupby("id_pessoa")
        out = pd.DataFrame({"paciente_internado": True, "primeira_internacao": g["inicio"].min(),
                            "n_internacoes": g.size(), "dias_internado": g["dias"].sum()})
        return out.reset_index()[SUMMARY_COLUMNS]
