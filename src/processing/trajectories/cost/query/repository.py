"""Query of the cost processing (recomputes nothing): the core repository + the cost series saved in
series/ (per patient, per month and year, and per cancer). Periods are "month" or "year"; the
saved columns are "mes" and "ano"."""
from dataclasses import dataclass, field

import pandas as pd

from trajectories.config.config import PROCESSINGS, default_output, resolve_views_base
from trajectories.config.storage import (COST_BY_CANCER_COLUMNS, PERIOD_COLUMN, SERIES_COLUMNS, SERIES_MEASURES,
                                         OutputLayout)
from trajectories.core.query.repository import Trajectory, TrajectoryRepository
from trajectories.cost.build.series import ALL_CANCERS

PERIOD_LABEL = {"month": "mês", "year": "ano"}          # shown in the app
ONCO_COLOR, OTHER_COLOR = "#d62728", "#7f9fbf"


def fill_gaps(series, period, start=None, end=None):
    """Series of one patient with every period from `start` to `end` (default: 1st and last with a
    procedure); periods without procedures enter with 0."""
    if series.empty:
        return series
    col = PERIOD_COLUMN[period]
    s = series.set_index(col).drop(columns="id_pessoa", errors="ignore")
    first = s.index.min() if start is None else start
    last = s.index.max() if end is None else end
    every = pd.date_range(first, last, freq="MS") if period == "month" else range(int(first), int(last) + 1)
    return s.reindex(every, fill_value=0).rename_axis(col).reset_index()


def time_axis(period, values):
    """x axis of the charts: one tick per month (every 3 or 12 months on long periods), one per year."""
    n = len(pd.Series(values).dropna().unique())
    step = max(1, -(-n // 12))                         # at most ~12 ticks; zooming in keeps the step
    if period == "year":
        return dict(dtick=step, tickformat="d")
    return dict(tickformat="%m/%Y", dtick=f"M{step}")


@dataclass
class CostTrajectory(Trajectory):
    """Procedures of 1 patient (in `items`, as in the clinical one) + the patient's cost series."""
    monthly: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SERIES_COLUMNS["month"]))
    yearly: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SERIES_COLUMNS["year"]))

    def cost_series(self, period="month", complete=True):
        """Patient cost per month or year: custo, custo_oncologico, n_procedimentos, n_sem_valor.
        complete=True: includes the periods without procedures (0)."""
        s = self.monthly if period == "month" else self.yearly
        return fill_gaps(s, period) if complete else s.drop(columns="id_pessoa", errors="ignore")

    def cards(self):
        """The cards at the top of the Paciente tab (the app shows exactly these)."""
        m = self.meta
        n = len(self.items)
        no_value = int(self.items["custo"].isna().sum()) if n else 0
        return pd.Series({
            "Grupo": m.get("grupo"), "Câncer": m.get("tipo_cancer"), "Sentinela": self.sentinel,
            "Custo total (R$)": float(self.monthly["custo"].sum()) if len(self.monthly) else 0.0,
            "Procedimentos": n, "Sem valor": f"{no_value:,} ({100 * no_value / n:.0f}%)" if n else "-",
        }, dtype=object)

    def summary(self):
        if not len(self.items):
            return f"paciente {self.id_pessoa} | sem procedimentos"
        m = self.meta
        return (f"paciente {self.id_pessoa} | grupo {m.get('grupo')} | câncer {m.get('tipo_cancer')} | "
                f"sentinela {self.sentinel.date() if self.sentinel else '-'} | "
                f"{len(self.items)} procedimentos de {self.items['data'].min():%Y-%m-%d} "
                f"a {self.items['data'].max():%Y-%m-%d}")

    def cost_figure(self, period="month", start=None, end=None):
        """Stacked bars: cost of the oncological procedures + of the others, per period."""
        import plotly.graph_objects as go
        col = PERIOD_COLUMN[period]
        s = self.cost_series(period)
        if start is not None:
            s = s[s[col] >= start]
        if end is not None:
            s = s[s[col] <= end]
        others = s["custo"] - s["custo_oncologico"]
        extra = s[["n_procedimentos", "n_sem_valor"]].to_numpy()
        tip = ("%{y:,.2f}<br>procedimentos no " + PERIOD_LABEL[period] + ": %{customdata[0]}"
               "<br>sem valor: %{customdata[1]}<extra>%{fullData.name}</extra>")
        fig = go.Figure([
            go.Bar(x=s[col], y=s["custo_oncologico"], name="oncológico", marker_color=ONCO_COLOR,
                   customdata=extra, hovertemplate=tip),
            go.Bar(x=s[col], y=others, name="demais", marker_color=OTHER_COLOR,
                   customdata=extra, hovertemplate=tip),
        ])
        sent = self.sentinel
        if sent is not None and len(s):
            x = sent.year if period == "year" else sent.to_period("M").start_time
            if s[col].min() <= x <= s[col].max():
                fig.add_vline(x=x, line_dash="dash", line_color="red")
                fig.add_annotation(x=x, y=1, yref="paper", text="sentinela", showarrow=False,
                                   font=dict(color="red"), yanchor="bottom")
        fig.update_layout(barmode="stack", height=380, hovermode="x unified",
                          yaxis_title=f"custo por {PERIOD_LABEL[period]} (R$)", xaxis=time_axis(period, s[col]),
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
        return fig


class CostRepository(TrajectoryRepository):
    """Reads the cost processing. folder=None: PROCEDIMENTOS_PASTA (or data/processamento/.../procedimentos)."""

    def __init__(self, folder=None):
        super().__init__(folder or default_output(resolve_views_base(PROCESSINGS["cost"].view), "cost"))

    @property
    def has_series(self):
        return self.layout.cost_by_cancer("month").exists()

    def series(self, period, id_pessoa):
        """Saved series (only periods with a procedure) of 1 patient."""
        f = self.layout.series_bucket(period, OutputLayout.bucket_of(id_pessoa, self.n_buckets))
        if not f.exists():
            return pd.DataFrame(columns=SERIES_COLUMNS[period])
        return pd.read_parquet(f, filters=[("id_pessoa", "==", int(id_pessoa))])

    def cost_series(self, id_pessoa, period="month", complete=True):
        s = self.series(period, id_pessoa)
        return fill_gaps(s, period) if complete else s

    def trajectory(self, id_pessoa):
        return CostTrajectory(int(id_pessoa), self._meta(id_pessoa), self.patient_items(id_pessoa),
                              monthly=self.series("month", id_pessoa), yearly=self.series("year", id_pessoa))

    def cost_by_cancer(self, period="month"):
        """Cost of all patients of each cancer, per month or year. Every cancer has every period of
        the data: a period without procedures has cost 0. Cancers in the rules order (pulmao,
        prostata, colorretal), then the 3 together."""
        col = PERIOD_COLUMN[period]
        f = self.layout.cost_by_cancer(period)
        tab = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=COST_BY_CANCER_COLUMNS[period])
        if len(tab):
            order = [*self.manifest["config"]["canceres_drg"], ALL_CANCERS]
            cancers = [c for c in order if c in set(tab["cancer"])] + sorted(set(tab["cancer"]) - set(order))
            first, last = tab[col].min(), tab[col].max()
            periods = (pd.date_range(first, last, freq="MS") if period == "month"
                       else range(int(first), int(last) + 1))
            grid = pd.MultiIndex.from_product([cancers, periods], names=["cancer", col])
            tab = (tab.set_index(["cancer", col]).reindex(grid, fill_value=0).reset_index())
        return tab

    def cancer_summary(self):
        """1 row per cancer, over the whole period: patients with the cancer (with or without a
        procedure), cost, oncological cost, procedures and without value."""
        types = list(self.manifest["config"]["canceres_drg"])
        total = self.cost_by_cancer("year").groupby("cancer")[SERIES_MEASURES].sum()
        flags = self.patients()[[f"cancer_{t}" for t in types]].fillna(False).astype(bool)
        patients = {**{t: int(flags[f"cancer_{t}"].sum()) for t in types}, ALL_CANCERS: int(flags.any(axis=1).sum())}
        out = total.reindex(list(patients), fill_value=0)
        out.insert(0, "pacientes", pd.Series(patients))
        return out.rename_axis("cancer").reset_index()


def cost_by_cancer_figure(tab, period="month", measure="custo"):
    """One line per cancer over the period (tab = CostRepository.cost_by_cancer)."""
    import plotly.graph_objects as go
    col = PERIOD_COLUMN[period]
    titles = {"custo": "custo total (R$)", "custo_oncologico": "custo oncológico (R$)"}
    fig = go.Figure()
    for cancer, t in tab.groupby("cancer", sort=False):
        fig.add_trace(go.Scatter(
            x=t[col], y=t[measure], name=cancer, mode="lines+markers",
            customdata=t[["n_pacientes", "n_procedimentos"]].to_numpy(),
            hovertemplate="%{y:,.2f}<br>pacientes: %{customdata[0]:,}<br>procedimentos: %{customdata[1]:,}"
                          "<extra>%{fullData.name}</extra>"))
    fig.update_layout(height=450, hovermode="x unified",
                      yaxis_title=f"{titles.get(measure, measure)} por {PERIOD_LABEL[period]}",
                      xaxis=time_axis(period, tab[col]),
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
    return fig
