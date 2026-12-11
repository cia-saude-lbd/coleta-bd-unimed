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
    def window_ends(summary, months, data_end):
        """id_pessoa -> (início, fim exclusivo) da janela de `months` meses a partir da 1ª internação, só dos
        pacientes com a janela inteira nos dados (fim <= o dia seguinte ao último dia dos dados)."""
        if summary.empty:
            return pd.DataFrame({c: pd.Series(dtype="datetime64[ns]") for c in ("inicio_janela", "fim_janela")},
                                index=pd.Index([], name="id_pessoa", dtype="int64"))
        start = pd.to_datetime(summary.set_index("id_pessoa")["primeira_internacao"])
        end = start + pd.DateOffset(months=int(months))
        complete = end <= pd.Timestamp(data_end) + pd.Timedelta(days=1)
        return pd.DataFrame({"inicio_janela": start[complete], "fim_janela": end[complete]})

    @staticmethod
    def in_window(items, windows):
        """True para o item do paciente dentro da janela dele (início <= data < fim)."""
        w = windows.reindex(items["id_pessoa"].to_numpy())
        data = items["data"].to_numpy()
        return ((data >= w["inicio_janela"].to_numpy()) & (data < w["fim_janela"].to_numpy()))

    def window_cost(self, items, summary, windows):
        """Por paciente internado: a janela está inteira nos dados? E o custo dele nela (todos os itens com
        valor do requisitante; vazio se a janela não está inteira)."""
        if summary.empty:
            return pd.DataFrame(columns=["id_pessoa", "janela_internacao_completa", "custo_janela_internacao"])
        cost = pd.to_numeric(items["custo"], errors="coerce")
        inside = items[self.in_window(items, windows) & cost.notna().to_numpy()]
        total = inside.groupby("id_pessoa")["custo"].sum()
        ids = summary["id_pessoa"]
        complete = ids.isin(windows.index)
        return pd.DataFrame({"id_pessoa": ids.to_numpy(), "janela_internacao_completa": complete.to_numpy(),
                             "custo_janela_internacao": total.reindex(ids).fillna(0.0).where(complete.to_numpy())
                             .to_numpy()})

    @staticmethod
    def summary(episodes):
        """1 linha por paciente com internação: a 1ª internação (sentinela), quantas e quantos dias."""
        if episodes.empty:
            return pd.DataFrame(columns=SUMMARY_COLUMNS)
        g = episodes.groupby("id_pessoa")
        out = pd.DataFrame({"paciente_internado": True, "primeira_internacao": g["inicio"].min(),
                            "n_internacoes": g.size(), "dias_internado": g["dias"].sum()})
        return out.reset_index()[SUMMARY_COLUMNS]
