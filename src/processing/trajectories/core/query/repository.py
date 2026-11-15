"""Consulta dos processamentos gravados (não recalcula nada)."""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from trajectories.config.config import default_output, resolve_views_base
from trajectories.config.storage import ITEM_COLUMNS, OutputLayout
from trajectories.core.formatting import PLOTLY_SEPARATORS

DAYS_PER_MONTH = 30.4375


def age_at(birth, date):
    """Anos completos em `date` (como se conta idade: o aniversário só conta no dia). `date` pode ser
    uma data única ou uma coluna de datas (uma por pessoa)."""
    birth = pd.to_datetime(birth)
    if isinstance(date, pd.Series):
        date = pd.to_datetime(date)
        year, month, day = date.dt.year, date.dt.month, date.dt.day
    else:
        date = pd.Timestamp(date)
        year, month, day = date.year, date.month, date.day
    before_birthday = (birth.dt.month > month) | ((birth.dt.month == month) & (birth.dt.day > day))
    return (year - birth.dt.year - before_birthday.astype(int)).astype("Int64")


@dataclass
class Trajectory:
    id_pessoa: int
    meta: pd.Series
    items: pd.DataFrame          # eventos (clinical) ou procedimentos (cost)

    @property
    def sentinel(self):
        v = self.meta.get("sentinela_data") if self.meta is not None else None
        return None if pd.isna(v) else pd.Timestamp(v)

    def relative(self, table, column="data"):
        """Qualquer tabela do paciente com datas (eventos, comorbidades...) + `mes_relativo_sentinela`:
        mês inteiro relativo ao sentinela. 0 = do dia do sentinela até 30 dias depois; 1 = de 30 a 60
        dias depois; -1 = nos 30 dias antes. Vazio se o paciente não tem sentinela."""
        out = table.copy()
        s = self.sentinel
        days = (pd.to_datetime(out[column]) - (s if s else pd.NaT)).dt.days
        out["mes_relativo_sentinela"] = np.floor(days / DAYS_PER_MONTH).astype("Int64")
        return out

    def relative_items(self):
        """Itens com `mes_relativo_sentinela` (ver relative)."""
        return self.relative(self.items)

    def cards(self):
        """Os cartões do topo da aba Paciente (o app mostra exatamente estes)."""
        m = self.meta
        return pd.Series({
            "Grupo": m.get("grupo"), "Câncer": m.get("tipo_cancer"), "Sentinela": self.sentinel,
            "Eventos": len(self.items), "Primeiro evento": m.get("primeiro_evento"),
            "Último evento": m.get("ultimo_evento"),
        }, dtype=object)

    def summary(self):
        if not len(self.items):
            return f"paciente {self.id_pessoa} | sem eventos"
        m = self.meta
        return (f"paciente {self.id_pessoa} | grupo {m.get('grupo')} | câncer {m.get('tipo_cancer')} | "
                f"sentinela {self.sentinel.date() if self.sentinel else '-'} | "
                f"{len(self.items)} eventos de {self.items['data'].min():%Y-%m-%d} "
                f"a {self.items['data'].max():%Y-%m-%d}")

    GRANULARITIES = {"day": "D", "week": "W-MON", "month": "MS", "year": "YS"}      # date_range freq
    PERIODS = {"day": "D", "week": "W", "month": "M", "year": "Y"}                  # to_period freq
    GRANULARITY_LABELS = {"day": "dia", "week": "semana", "month": "mês", "year": "ano"}   # exibido no app
    TICK_FORMATS = {"day": "%d/%m/%Y", "week": "%d/%m/%Y", "month": "%m/%Y", "year": "%Y"}
    PERIOD_LENGTH = {"day": pd.Timedelta(days=1), "week": pd.Timedelta(days=7),
                     "month": pd.Timedelta(days=31), "year": pd.Timedelta(days=366)}

    MAX_TICKS = 12
    DAY_MS = 86_400_000

    def time_axis(self, granularity, periods):
        """Ajustes do eixo x: passo fixo entre ticks de pelo menos um período, para que o zoom nunca
        mostre dois ticks com o mesmo rótulo (ex.: 04/07/2024 a cada poucas horas), e no máximo cerca
        de MAX_TICKS ticks em todo o intervalo."""
        periods = pd.DatetimeIndex(periods)
        step = max(1, -(-len(periods) // self.MAX_TICKS))          # períodos entre dois ticks
        if granularity in ("month", "year"):
            dtick = f"M{step * (12 if granularity == 'year' else 1)}"
        else:
            dtick = step * (7 if granularity == "week" else 1) * self.DAY_MS
        return dict(tickformat=self.TICK_FORMATS[granularity], dtick=dtick,
                    tick0=periods[0] if len(periods) else None)

    def period_end(self, start, granularity):
        """Último instante coberto pelo período que começa em `start` (ex.: um ano: o ano inteiro)."""
        return pd.Timestamp(start) + self.PERIOD_LENGTH[granularity]

    def auto_granularity(self):
        days = (self.items["data"].max() - self.items["data"].min()).days if len(self.items) else 0
        return "day" if days <= 60 else "week" if days <= 540 else "month"

    def series(self, granularity="month", labels=None, top=5, by="rotulo"):
        """Itens por período: coluna `total` + uma por rótulo (padrão: os `top` mais frequentes).
        by="categoria": uma por categoria (grupo de grupos dos rótulos). Períodos sem itens entram com 0."""
        it = self.items
        if it.empty:
            return pd.DataFrame(columns=["total"])
        freq = self.GRANULARITIES[granularity]
        per = it["data"].dt.to_period(self.PERIODS[granularity]).dt.start_time.dt.normalize()
        if labels is None:
            labels = it[by].value_counts().index[:top].tolist()
        tab = pd.crosstab(per, it[by]).reindex(columns=list(labels), fill_value=0)
        tab.insert(0, "total", it.groupby(per).size())
        every = pd.date_range(tab.index.min(), tab.index.max(), freq=freq)
        return tab.reindex(every, fill_value=0).rename_axis("periodo")

    @staticmethod
    def _line(name, by):
        """Total: cinza pontilhado; categoria: a cor da categoria; rótulo: a paleta padrão."""
        from trajectories.config.rules import CATEGORY_COLORS
        if name == "total":
            return dict(width=3, color="#444", dash="dot")
        return dict(width=1.5, color=CATEGORY_COLORS.get(name) if by == "categoria" else None, dash="solid")

    def line_figure(self, granularity="month", labels=None, top=5, start=None, end=None, by="rotulo"):
        import plotly.graph_objects as go
        s = self.series(granularity, labels, top, by)
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        fig = go.Figure()
        for c in s.columns:
            fig.add_trace(go.Scatter(x=s.index, y=s[c], name=c, mode="lines+markers", line=self._line(c, by)))
        if (self.sentinel and not s.empty
                and s.index.min() <= self.sentinel <= self.period_end(s.index.max(), granularity)):
            fig.add_vline(x=self.sentinel, line_dash="dash", line_color="red")
            fig.add_annotation(x=self.sentinel, y=1, yref="paper", text="sentinela",
                               showarrow=False, font=dict(color="red"), yanchor="bottom")
        fig.update_layout(height=380, hovermode="x unified", separators=PLOTLY_SEPARATORS,
                          yaxis_title=f"eventos por {self.GRANULARITY_LABELS[granularity]}",
                          xaxis=self.time_axis(granularity, s.index),
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
        return fig

    MONTHS_BEFORE = 24           # faixa destacada antes do sentinela no gráfico (a mesma do Sankey)

    def figure_with_comorbidities(self, comorbidities, granularity="month", labels=None, top=5, start=None,
                                  end=None, expand=True, by="rotulo"):
        """Dois painéis com o eixo do tempo compartilhado: em cima a trajetória (como line_figure), embaixo
        uma raia por comorbidade (a tabela repo.detail("comorbidades", id): data, comorbidade,
        classificacao). O sentinela atravessa os dois painéis e os MONTHS_BEFORE meses antes dele ficam
        sombreados. expand=True: o eixo também cobre comorbidades fora do período dos itens."""
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots

        label = self.GRANULARITY_LABELS[granularity]
        s = self.series(granularity, labels, top, by)
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        comorb = comorbidities.dropna(subset=["data", "comorbidade"])
        names = comorb.groupby("comorbidade")["data"].min().sort_values().index.tolist()   # 1ª a surgir no topo
        # alturas em pixels: painel de cima, vão (eixo + legenda dos eventos + título de baixo), painel
        # de baixo
        top_h, gap, bottom_h = 330, 140, max(150, 34 * len(names) + 50)
        area = top_h + gap + bottom_h
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=gap / area,
                            row_heights=[top_h, bottom_h],
                            subplot_titles=(f"Trajetória — eventos por {label}",
                                            "Comorbidades — data de cada registro"))

        for c in s.columns:
            fig.add_trace(go.Scatter(x=s.index, y=s[c], name=c, mode="lines+markers", legend="legend",
                                     line=self._line(c, by)), row=1, col=1)

        if len(comorb):
            # raia: linha fina do 1º ao último registro de cada comorbidade
            ext = comorb.groupby("comorbidade")["data"].agg(["min", "max"])
            xs, ys = [], []
            for name, (first, last) in ext.iterrows():
                xs += [first, last, None]
                ys += [name, name, None]
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="rgba(150,150,150,0.5)", width=6),
                                     hoverinfo="skip", showlegend=False), row=2, col=1)
            sent = self.sentinel
            # cores fora da paleta das linhas de eventos e que não lembram OURO/PRATA (a
            # classificação); cheio = antes do sentinela, vazado = depois
            phases = ([("registrada antes do sentinela", comorb["data"] < sent, "#17becf", "diamond"),
                       ("registrada depois do sentinela", comorb["data"] >= sent, "#d62790", "diamond-open")]
                      if sent is not None else [("comorbidade", pd.Series(True, index=comorb.index), "#17becf", "diamond")])
            for name, m, color, symbol in phases:
                pts = comorb[m]
                if len(pts):
                    fig.add_trace(go.Scatter(
                        x=pts["data"], y=pts["comorbidade"], mode="markers", name=name, legend="legend2",
                        customdata=pts[["classificacao"]].to_numpy(),
                        marker=dict(symbol=symbol, size=13, color=color, line=dict(color=color, width=2)),
                        hovertemplate="<b>%{y}</b><br>%{x|%d/%m/%Y}<br>classificação: %{customdata[0]}"
                                      "<extra></extra>"), row=2, col=1)

        sent = self.sentinel
        if sent is not None:
            fig.add_vrect(x0=sent - pd.DateOffset(months=self.MONTHS_BEFORE), x1=sent, row="all", col=1,
                          fillcolor="red", opacity=0.06, line_width=0, layer="below")
            fig.add_vline(x=sent, row="all", col=1, line_dash="dash", line_color="red")
            # rótulos dentro do painel de cima (fora dele colidem com o título)
            fig.add_annotation(x=sent, y=0.99, xref="x", yref="y domain", text=" sentinela", showarrow=False,
                               font=dict(color="red"), xanchor="left", yanchor="top")
            fig.add_annotation(x=sent, y=0.91, xref="x", yref="y domain", text=f"◀ {self.MONTHS_BEFORE} meses antes",
                               showarrow=False, font=dict(color="rgba(220,80,80,0.9)", size=11),
                               xanchor="right", yanchor="top")

        # ~1 mês de folga antes do 1º ponto: sem ela, itens num único mês ficam colados na borda
        x0 = s.index.min() - pd.Timedelta(days=31) if len(s) else (comorb["data"].min() if len(comorb) else None)
        x1 = s.index.max() + pd.Timedelta(days=31) if len(s) else (comorb["data"].max() if len(comorb) else None)
        if expand and len(comorb):
            x0 = min(x0, comorb["data"].min() - pd.Timedelta(days=31))
            x1 = max(x1, comorb["data"].max() + pd.Timedelta(days=31))
        if x0 is not None:
            fig.update_xaxes(range=[x0, x1])
        tick = self.time_axis(granularity, s.index if len(s) else
                              comorb["data"].dt.to_period(self.PERIODS[granularity]).dt.start_time.sort_values())
        fig.update_xaxes(showticklabels=True, row=1, col=1, **tick)
        fig.update_xaxes(row=2, col=1, **tick)
        fig.update_yaxes(title_text="eventos", row=1, col=1)
        fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(names)), row=2, col=1)
        top_bottom = fig.layout.yaxis.domain[0]                      # base do painel de cima
        fig.update_layout(
            height=area + 40 + 90, hovermode="closest", separators=PLOTLY_SEPARATORS, margin=dict(l=10, r=10, t=40, b=90),
            legend=dict(orientation="h", x=0, xanchor="left", y=top_bottom - 35 / area, yanchor="top",
                        title=dict(text="Eventos: ")),
            legend2=dict(orientation="h", x=0, xanchor="left", y=-35 / area, yanchor="top",
                         title=dict(text="Comorbidades: ")),
        )
        return fig

    def __repr__(self):
        return f"Trajectory({self.summary()})"


class TrajectoryRepository:
    """Lê um processamento gravado, clinical (linhas = eventos) ou cost (linhas = procedimentos): o tipo
    vem do manifesto. folder=None: o clinical (TRAJETORIAS_PASTA)."""

    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else default_output(resolve_views_base())
        manifest = self.folder / "manifesto.json"
        if not manifest.exists():
            raise FileNotFoundError(
                f"Sem processamento em {self.folder}. Rode antes: python main.py clinical process "
                "(ou cost process)")
        self.manifest = json.loads(manifest.read_text(encoding="utf-8"))
        self.items_name = self.manifest["config"].get("nome_itens", "eventos")
        self.layout = OutputLayout(self.folder, self.items_name)
        self.item_columns = ITEM_COLUMNS[self.items_name]
        self.n_buckets = int(self.manifest["config"]["n_buckets"])
        self._patients = None

    def quality(self):
        return json.loads(self.layout.quality.read_text(encoding="utf-8"))

    def patients(self):
        """Tabela de pacientes + `idade_atual`, calculada hoje a partir da data de nascimento (a coluna `idade`
        da view pessoa é a idade no dia da extração, mesmo para quem saiu do plano).
        `idade_no_sentinela` é recalculada em anos completos (processamentos antigos gravavam com decimais)."""
        if self._patients is None:
            self._patients = pd.read_parquet(self.layout.patients)
            if "data_nascimento" in self._patients:
                pos = self._patients.columns.get_loc("data_nascimento") + 1
                self._patients.insert(pos, "idade_atual",
                                      age_at(self._patients["data_nascimento"], pd.Timestamp.today().normalize()))
                if "sentinela_data" in self._patients:
                    self._patients["idade_no_sentinela"] = age_at(self._patients["data_nascimento"],
                                                                  self._patients["sentinela_data"])
        return self._patients

    def groups(self):
        """Pacientes por grupo (cancer_com_sentinela primeiro, sem_sinal_cancer por último), com % e o significado de cada grupo."""
        from trajectories.config.rules import GROUPS, in_group_order
        g = self.patients()["grupo"].value_counts()
        g = g.reindex(in_group_order(list(g.index))).rename_axis("grupo").to_frame("pacientes")
        g["%"] = (100 * g["pacientes"] / g["pacientes"].sum()).round(1)
        g["significado"] = g.index.map(GROUPS)
        return g

    def cohort(self, group="cancer_com_sentinela", cancer_type=None):
        """ids do grupo, opcionalmente só de um tipo (pulmao, prostata, colorretal)."""
        p = self.patients()
        m = p["grupo"].eq(group) if group else pd.Series(True, index=p.index)
        if cancer_type:
            m &= p[f"cancer_{cancer_type}"].fillna(False)
        return p.loc[m, "id_pessoa"].tolist()

    def patient_items(self, id_pessoa):
        """Linhas (eventos ou procedimentos) de 1 paciente, em ordem de data. Só as colunas do formato
        atual: colunas que saíram (ex.: valor_unitario dos eventos) somem mesmo em processamentos antigos."""
        f = self.layout.items_bucket(OutputLayout.bucket_of(id_pessoa, self.n_buckets))
        if not f.exists():
            return pd.DataFrame(columns=self.item_columns)
        items = pd.read_parquet(f, filters=[("id_pessoa", "==", int(id_pessoa))])
        return items[[c for c in items.columns if c in self.item_columns]]

    def _meta(self, id_pessoa):
        p = self.patients()
        row = p[p["id_pessoa"] == int(id_pessoa)]
        return row.iloc[0] if len(row) else pd.Series(dtype=object)

    def trajectory(self, id_pessoa):
        return Trajectory(int(id_pessoa), self._meta(id_pessoa), self.patient_items(id_pessoa))

    def detail(self, table, id_pessoa):
        """Todas as linhas e colunas de uma tabela de detalhe (pessoa, drg, comorbidades,
        programas) do paciente."""
        folder = self.layout.detail_bucket(table, OutputLayout.bucket_of(id_pessoa, self.n_buckets))
        read = [pd.read_parquet(f, filters=[("id_pessoa", "==", int(id_pessoa))])
                for f in sorted(folder.glob("*.parquet"))]
        parts = [p for p in read if len(p)]
        if parts:
            return pd.concat(parts, ignore_index=True)
        return read[0] if read else pd.DataFrame()       # sem linhas, mas com as colunas da tabela

    def items_of(self, ids=None, columns=None):
        """Linhas de vários pacientes; lê só os buckets necessários. ids=None: todos."""
        if ids is None:
            files = sorted(self.layout.items_dir.glob("bucket=*.parquet"))
            parts = [pd.read_parquet(f, columns=columns) for f in files]
        else:
            per_bucket = {}
            for i in ids:
                per_bucket.setdefault(OutputLayout.bucket_of(i, self.n_buckets), []).append(int(i))
            parts = [pd.read_parquet(self.layout.items_bucket(b), columns=columns,
                                     filters=[("id_pessoa", "in", ids_b)])
                     for b, ids_b in per_bucket.items() if self.layout.items_bucket(b).exists()]
        parts = [p for p in parts if len(p)]
        if not parts:
            return pd.DataFrame(columns=columns or self.item_columns)
        items = pd.concat(parts, ignore_index=True)
        return items if columns else items[[c for c in items.columns if c in self.item_columns]]
