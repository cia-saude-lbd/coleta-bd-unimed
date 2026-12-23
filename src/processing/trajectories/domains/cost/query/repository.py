"""Consulta do processamento de custo (não recalcula nada): o repositório do core + as séries de custo
gravadas em series/ (por paciente, por dia, mês e ano, e por câncer, por mês e ano). Os períodos são
"day", "month" ou "year"; as colunas gravadas são "dia", "mes" e "ano".
Também lê a imputação de medicamento e material: o manifesto de imputacao/ (`cost impute`) e a tabela de
preços públicos de precos_publicos/ (`cost prices`)."""
import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from trajectories.config.config import PROCESSINGS, default_output, resolve_views_base
from trajectories.config.storage import (COST_BY_CANCER_COLUMNS, PERIOD_COLUMN, SERIES_COLUMNS, SERIES_MEASURES,
                                         OutputLayout)
from trajectories.core.formatting import PLOTLY_SEPARATORS, thousands
from trajectories.core.query.repository import Trajectory, TrajectoryRepository
from trajectories.domains.cost.build.drug_prices.imputation import IMPUTATION_KEY
from trajectories.domains.cost.build.drug_prices.price_table import OUTPUT as PRICE_TABLE, PRICES_FOLDER
from trajectories.domains.cost.build.drug_prices.quantities import QuantityStore
from trajectories.domains.cost.build.inflation import IMPUTED
from trajectories.domains.cost.build.series import ALL_CANCERS

PERIOD_LABEL = {"day": "dia", "month": "mês", "year": "ano"}      # mostrado no app
ONCO_COLOR, OTHER_COLOR = "#d62728", "#7f9fbf"
# gráfico do custo imputado: medicamento e material nas 2 primeiras cores categóricas; o resto em cinza
IMPUTED_COLORS = {"MEDICAMENTO": "#257de0", "MATERIAL": "#f47230"}
REST_COLOR = "#a3a3a3"
IMPUTED_LABELS = {"MEDICAMENTO": "medicamento (imputado)", "MATERIAL": "material (imputado)"}


def fill_gaps(series, period, start=None, end=None):
    """Série de um paciente com todos os períodos de `start` a `end` (padrão: 1º e último com
    procedimento); períodos sem procedimentos entram com 0."""
    if series.empty:
        return series
    col = PERIOD_COLUMN[period]
    s = series.set_index(col).drop(columns="id_pessoa", errors="ignore")
    first = s.index.min() if start is None else start
    last = s.index.max() if end is None else end
    if period == "year":
        every = range(int(first), int(last) + 1)
    else:
        every = pd.date_range(first, last, freq="D" if period == "day" else "MS")
    return s.reindex(every, fill_value=0).rename_axis(col).reset_index()


def time_axis(period, values):
    """Eixo x dos gráficos: um tick por mês (a cada 3 ou 12 meses em períodos longos), um por ano.
    No diário, um tick por mês em 1 ano (o app mostra um ano por vez)."""
    if period == "day":
        n_days = len(pd.Series(values).dropna().unique())
        return dict(tickformat="%d/%m/%Y", dtick=f"M{max(1, -(-n_days // 366))}")
    n = len(pd.Series(values).dropna().unique())
    step = max(1, -(-n // 12))                         # no máximo ~12 ticks; o zoom mantém o passo
    if period == "year":
        return dict(dtick=step, tickformat="d")
    return dict(tickformat="%m/%Y", dtick=f"M{step}")


@dataclass
class CostTrajectory(Trajectory):
    """Procedimentos de 1 paciente (em `items`, como no clínico) + as séries de custo do paciente."""
    daily: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SERIES_COLUMNS["day"]))
    monthly: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SERIES_COLUMNS["month"]))
    yearly: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SERIES_COLUMNS["year"]))

    def cost_series(self, period="month", complete=True):
        """Custo do paciente por dia, mês ou ano: custo, custo_oncologico, n_procedimentos, n_sem_valor.
        complete=True: inclui os períodos sem procedimentos (0)."""
        s = {"day": self.daily, "month": self.monthly, "year": self.yearly}[period]
        return fill_gaps(s, period) if complete else s.drop(columns="id_pessoa", errors="ignore")

    def _imputed_rows(self):
        """Linhas com custo imputado (medicamento e material, `cost impute`). Nelas o custo_tabela é vazio:
        o `custo` é o imputado corrigido pela inflação."""
        if IMPUTED not in self.items.columns:
            return np.zeros(len(self.items), dtype=bool)
        return self.items[IMPUTED].notna().to_numpy(dtype=bool)

    def cards(self):
        """Os cards no topo da aba Paciente (o app mostra exatamente estes). O custo de medicamento e material
        imputado já está no custo total; o card ao lado mostra quanto dele é imputado ("-": nada imputado)."""
        m = self.meta
        n = len(self.items)
        valued = int(self.items["custo"].notna().sum()) if n else 0
        imputed = self.items.loc[self._imputed_rows(), "custo"] if n else pd.Series(dtype="float64")
        return pd.Series({
            "Grupo": m.get("grupo"), "Câncer": m.get("tipo_cancer"), "Sentinela": self.sentinel,
            "Custo total (R$)": float(self.monthly["custo"].sum()) if len(self.monthly) else 0.0,
            "Custo med/mat imputado (R$)": imputed.sum(min_count=1),
            "Procedimentos": n, "Com valor": f"{thousands(valued)} ({100 * valued / n:.0f}%)" if n else "-",
        }, dtype=object)

    def imputed_series(self, period="month"):
        """Custo do paciente por período (só os com procedimento) separado em medicamento imputado, material
        imputado e demais (o resto do custo), corrigido pela inflação. A soma das três é o `custo` da série."""
        col = PERIOD_COLUMN[period]
        columns = [col, *IMPUTED_COLORS, "demais"]
        it = self.items
        if not len(it):
            return pd.DataFrame(columns=columns)
        key = {"day": it["data"].dt.normalize(), "month": it["data"].dt.to_period("M").dt.start_time,
               "year": it["data"].dt.year}[period].rename(col)
        rows = self._imputed_rows()
        kind = it["tipo"].astype("string").str.upper()
        parts = {k: it["custo"].where(rows & kind.eq(k).fillna(False).to_numpy(dtype=bool)) for k in IMPUTED_COLORS}
        parts["demais"] = it["custo"].where(~rows)
        out = pd.DataFrame(parts).groupby(key).sum().reset_index()
        return out[columns]

    def imputed_figure(self, period="month", start=None, end=None):
        """Barras empilhadas: medicamento imputado + material imputado + demais, por período (a altura é a
        mesma do gráfico de custo; muda só a separação)."""
        import plotly.graph_objects as go
        col = PERIOD_COLUMN[period]
        s = fill_gaps(self.imputed_series(period), period, start, end)
        tip = "R$ %{y:,.2f}<extra>%{fullData.name}</extra>"
        fig = go.Figure([go.Bar(x=s[col], y=s[k], name=IMPUTED_LABELS[k], marker_color=c, hovertemplate=tip)
                         for k, c in IMPUTED_COLORS.items()]
                        + [go.Bar(x=s[col], y=s["demais"], name="demais", marker_color=REST_COLOR,
                                  hovertemplate=tip)])
        return self._finish(fig, s, period)

    def _finish(self, fig, s, period):
        """Linha do sentinela e layout dos gráficos de barras do paciente."""
        col = PERIOD_COLUMN[period]
        sent = self.sentinel
        if sent is not None and len(s):
            x = {"day": sent.normalize(), "month": sent.to_period("M").start_time, "year": sent.year}[period]
            if s[col].min() <= x <= s[col].max():
                fig.add_vline(x=x, line_dash="dash", line_color="red")
                fig.add_annotation(x=x, y=1, yref="paper", text="sentinela", showarrow=False,
                                   font=dict(color="red"), yanchor="bottom")
        fig.update_layout(barmode="stack", height=380, hovermode="x unified", separators=PLOTLY_SEPARATORS,
                          yaxis_title=f"custo por {PERIOD_LABEL[period]} (R$)", xaxis=time_axis(period, s[col]),
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
        return fig

    def summary(self):
        if not len(self.items):
            return f"paciente {self.id_pessoa} | sem procedimentos"
        m = self.meta
        return (f"paciente {self.id_pessoa} | grupo {m.get('grupo')} | câncer {m.get('tipo_cancer')} | "
                f"sentinela {self.sentinel.date() if self.sentinel else '-'} | "
                f"{len(self.items)} procedimentos de {self.items['data'].min():%Y-%m-%d} "
                f"a {self.items['data'].max():%Y-%m-%d}")

    def cost_figure(self, period="month", start=None, end=None):
        """Barras empilhadas: custo dos procedimentos oncológicos + dos demais, por período, de `start`
        a `end` (padrão: 1º e último com procedimento; os vazios entram com 0, mesmo fora dos dados,
        ex.: o ano inteiro no diário)."""
        import plotly.graph_objects as go
        col = PERIOD_COLUMN[period]
        s = fill_gaps(self.cost_series(period, complete=False), period, start, end)
        others = s["custo"] - s["custo_oncologico"]
        extra = np.column_stack([s["n_procedimentos"], s["n_procedimentos"] - s["n_sem_valor"]])
        tip = ("R$ %{y:,.2f}<br>procedimentos no " + PERIOD_LABEL[period] + ": %{customdata[0]:,}"
               "<br>com valor: %{customdata[1]:,}<extra>%{fullData.name}</extra>")
        fig = go.Figure([
            go.Bar(x=s[col], y=s["custo_oncologico"], name="oncológico", marker_color=ONCO_COLOR,
                   customdata=extra, hovertemplate=tip),
            go.Bar(x=s[col], y=others, name="demais", marker_color=OTHER_COLOR,
                   customdata=extra, hovertemplate=tip),
        ])
        return self._finish(fig, s, period)


class CostRepository(TrajectoryRepository):
    """Lê o processamento de custo. folder=None: CUSTOS_PASTA (ou data/processamento/.../custos)."""

    def __init__(self, folder=None):
        super().__init__(folder or default_output(resolve_views_base(PROCESSINGS["cost"].view), "cost"))

    @property
    def has_series(self):
        return self.layout.cost_by_cancer("month").exists()

    def embedding_runs(self):
        """{pasta: manifesto} dos mapas dos procedimentos gravados por `main.py cost embeddings` (um por
        modelo x agrupamento), do mais novo ao mais antigo; {} se nenhum foi gerado."""
        runs = {}
        for f in self.layout.embeddings_dir.glob("*/manifesto.json"):
            if self.layout.procedure_embeddings(f.parent.name).exists():
                runs[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
        # do mais novo ao mais antigo; na mesma rodada, o bertopic antes do kmeans
        return dict(sorted(runs.items(), key=lambda kv: (kv[1].get("gerado_em", ""), kv[1].get("agrupamento") == "bertopic"),
                           reverse=True))

    def procedure_embeddings(self, run):
        """(mapa dos procedimentos, manifesto) de um mapa (`run` = a pasta: <modelo>_<agrupamento>); (None,
        None) se não foi gerado."""
        f = self.layout.procedure_embeddings(run)
        if not f.exists():
            return None, None
        info = json.loads(self.layout.embeddings_manifest(run).read_text(encoding="utf-8"))
        return pd.read_parquet(f), info

    def procedure_embeddings_by_cancer(self, run):
        """Os números de cada código em cada câncer (PROCEDURE_BY_CANCER_COLUMNS) de um mapa; None se não há."""
        f = self.layout.procedure_embeddings_by_cancer(run)
        return pd.read_parquet(f) if f.exists() else None

    @property
    def has_imputation(self):
        """O custo de medicamento e material imputado está nos procedimentos (`cost impute` rodou depois do
        último `cost process`, que apaga a imputação e o resumo dela no manifesto)."""
        return IMPUTATION_KEY in self.manifest

    def imputation_summary(self):
        """O resumo da imputação gravado no manifesto do processamento (linhas, custo, o que ficou FORA); None
        sem imputação."""
        return self.manifest.get(IMPUTATION_KEY)

    def imputation(self):
        """O manifesto da imputação de medicamento e material (imputacao/manifesto.json, de `cost impute`):
        o resumo, as regras, a cobertura por tipo e ano, o que ficou FORA e os códigos fracionados. None se a
        imputação não está nos procedimentos (has_imputation)."""
        if not self.has_imputation:
            return None
        f = QuantityStore(self.layout.root).manifest
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else self.manifest[IMPUTATION_KEY]

    def public_prices(self):
        """(tabela, manifesto) dos preços públicos por código (precos_publicos/, de `cost prices`): 1 linha por
        código de medicamento e material, com a fonte e o preço (ou o motivo de não ter). (None, None) se não
        foi gerada."""
        folder = self.layout.root / PRICES_FOLDER
        if not (folder / PRICE_TABLE).exists():
            return None, None
        info = folder / "manifesto.json"
        return (pd.read_parquet(folder / PRICE_TABLE),
                json.loads(info.read_text(encoding="utf-8")) if info.exists() else {})

    def series(self, period, id_pessoa):
        """Série gravada (só períodos com procedimento) de 1 paciente."""
        f = self.layout.series_bucket(period, OutputLayout.bucket_of(id_pessoa, self.n_buckets))
        if not f.exists():
            return pd.DataFrame(columns=SERIES_COLUMNS[period])
        return pd.read_parquet(f, filters=[("id_pessoa", "==", int(id_pessoa))])

    def cost_series(self, id_pessoa, period="month", complete=True):
        s = self.series(period, id_pessoa)
        return fill_gaps(s, period) if complete else s

    def trajectory(self, id_pessoa):
        return CostTrajectory(int(id_pessoa), self._meta(id_pessoa), self.patient_items(id_pessoa),
                              daily=self.series("day", id_pessoa), monthly=self.series("month", id_pessoa),
                              yearly=self.series("year", id_pessoa))

    def cost_by_cancer(self, period="month"):
        """Custo de todos os pacientes de cada câncer, por mês ou ano (não há por dia). Todo câncer tem todos os períodos
        dos dados: um período sem procedimentos tem custo 0. Cânceres na ordem das regras (pulmao,
        prostata, colorretal), depois os 3 juntos."""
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
        """1 linha por câncer, no período inteiro: pacientes com o câncer (com ou sem
        procedimento), custo, custo oncológico, procedimentos e sem valor."""
        types = list(self.manifest["config"]["canceres_drg"])
        total = self.cost_by_cancer("year").groupby("cancer")[SERIES_MEASURES].sum()
        flags = self.patients()[[f"cancer_{t}" for t in types]].fillna(False).astype(bool)
        patients = {**{t: int(flags[f"cancer_{t}"].sum()) for t in types}, ALL_CANCERS: int(flags.any(axis=1).sum())}
        out = total.reindex(list(patients), fill_value=0)
        out.insert(0, "pacientes", pd.Series(patients))
        return out.rename_axis("cancer").reset_index()


def cost_by_cancer_figure(tab, period="month", measure="custo"):
    """Uma linha por câncer ao longo do período (tab = CostRepository.cost_by_cancer)."""
    import plotly.graph_objects as go
    col = PERIOD_COLUMN[period]
    titles = {"custo": "custo total (R$)", "custo_oncologico": "custo oncológico (R$)"}
    fig = go.Figure()
    for cancer, t in tab.groupby("cancer", sort=False):
        fig.add_trace(go.Scatter(
            x=t[col], y=t[measure], name=cancer, mode="lines+markers",
            customdata=t[["n_pacientes", "n_procedimentos"]].to_numpy(),
            hovertemplate="R$ %{y:,.2f}<br>pacientes: %{customdata[0]:,}<br>procedimentos: %{customdata[1]:,}"
                          "<extra>%{fullData.name}</extra>"))
    fig.update_layout(height=450, hovermode="x unified", separators=PLOTLY_SEPARATORS,
                      yaxis_title=f"{titles.get(measure, measure)} por {PERIOD_LABEL[period]}",
                      xaxis=time_axis(period, tab[col]),
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
    return fig
