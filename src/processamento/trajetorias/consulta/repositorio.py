"""Consulta das trajetórias já processadas (não recalcula nada)."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ..config.armazenamento import COLUNAS_EVENTO, LayoutSaida
from ..config.config import Config


DIAS_POR_MES = 30.4375


def idade_em(nascimento, data):
    """Anos completos em `data` (como se conta idade: só faz aniversário no dia). `data` pode ser
    uma data só ou uma coluna de datas (uma por pessoa)."""
    nasc = pd.to_datetime(nascimento)
    if isinstance(data, pd.Series):
        data = pd.to_datetime(data)
        ano, mes, dia = data.dt.year, data.dt.month, data.dt.day
    else:
        data = pd.Timestamp(data)
        ano, mes, dia = data.year, data.month, data.day
    antes_do_aniversario = (nasc.dt.month > mes) | ((nasc.dt.month == mes) & (nasc.dt.day > dia))
    return (ano - nasc.dt.year - antes_do_aniversario.astype(int)).astype("Int64")


@dataclass
class Trajetoria:
    id_pessoa: int
    meta: pd.Series
    eventos: pd.DataFrame

    @property
    def sentinela(self):
        v = self.meta.get("sentinela_data") if self.meta is not None else None
        return None if pd.isna(v) else pd.Timestamp(v)

    def relativo(self, tabela, coluna="data"):
        """Qualquer tabela do paciente com datas (eventos, comorbidades...) + `mes_relativo_sentinela`:
        mês inteiro relativo ao sentinela. 0 = do dia do sentinela até 30 dias depois; 1 = 30 a 60
        dias depois; -1 = nos 30 dias antes. Vazio se o paciente não tem sentinela."""
        out = tabela.copy()
        s = self.sentinela
        dias = (pd.to_datetime(out[coluna]) - (s if s else pd.NaT)).dt.days
        out["mes_relativo_sentinela"] = np.floor(dias / DIAS_POR_MES).astype("Int64")
        return out

    def relativa(self):
        """Eventos com `mes_relativo_sentinela` (ver relativo)."""
        return self.relativo(self.eventos)

    def cartoes(self):
        """Os cartões do topo da aba Paciente (o app mostra exatamente estes)."""
        m = self.meta
        return pd.Series({
            "Grupo": m.get("grupo"), "Câncer": m.get("tipo_cancer"), "Sentinela": self.sentinela,
            "Eventos": len(self.eventos), "Primeiro evento": m.get("primeiro_evento"),
            "Último evento": m.get("ultimo_evento"),
        }, dtype=object)

    def resumo(self):
        if not len(self.eventos):
            return f"paciente {self.id_pessoa} | sem eventos"
        m = self.meta
        return (f"paciente {self.id_pessoa} | grupo {m.get('grupo')} | câncer {m.get('tipo_cancer')} | "
                f"sentinela {self.sentinela.date() if self.sentinela else '-'} | "
                f"{len(self.eventos)} eventos de {self.eventos['data'].min():%Y-%m-%d} "
                f"a {self.eventos['data'].max():%Y-%m-%d}")

    GRANULARIDADES = {"dia": "D", "semana": "W-MON", "mês": "MS"}

    def granularidade_auto(self):
        dias = (self.eventos["data"].max() - self.eventos["data"].min()).days if len(self.eventos) else 0
        return "dia" if dias <= 60 else "semana" if dias <= 540 else "mês"

    def serie(self, granularidade="mês", rotulos=None, top=5):
        """Eventos por período: coluna `total` + uma por rótulo (padrão: os `top` mais
        frequentes). Períodos sem evento entram com 0."""
        ev = self.eventos
        if ev.empty:
            return pd.DataFrame(columns=["total"])
        freq = self.GRANULARIDADES[granularidade]
        per = ev["data"].dt.to_period(freq.split("-")[0].replace("MS", "M")).dt.start_time.dt.normalize()
        if rotulos is None:
            rotulos = ev["rotulo"].value_counts().index[:top].tolist()
        tab = pd.crosstab(per, ev["rotulo"]).reindex(columns=list(rotulos), fill_value=0)
        tab.insert(0, "total", ev.groupby(per).size())
        todos = pd.date_range(tab.index.min(), tab.index.max(), freq=freq)
        return tab.reindex(todos, fill_value=0).rename_axis("periodo")

    def figura_linhas(self, granularidade="mês", rotulos=None, top=5, inicio=None, fim=None):
        import plotly.graph_objects as go
        s = self.serie(granularidade, rotulos, top)
        if inicio is not None:
            s = s[s.index >= pd.Timestamp(inicio)]
        if fim is not None:
            s = s[s.index <= pd.Timestamp(fim)]
        fig = go.Figure()
        for c in s.columns:
            total = c == "total"
            fig.add_trace(go.Scatter(x=s.index, y=s[c], name=c, mode="lines+markers",
                                     line=dict(width=3 if total else 1.5, color="#444" if total else None,
                                               dash="dot" if total else "solid")))
        if self.sentinela and not s.empty and s.index.min() <= self.sentinela <= s.index.max() + pd.Timedelta(days=31):
            fig.add_vline(x=self.sentinela, line_dash="dash", line_color="red")
            fig.add_annotation(x=self.sentinela, y=1, yref="paper", text="sentinela",
                               showarrow=False, font=dict(color="red"), yanchor="bottom")
        fig.update_layout(height=380, hovermode="x unified", yaxis_title=f"eventos por {granularidade}",
                          xaxis=dict(tickformat="%m/%Y" if granularidade == "mês" else "%d/%m/%Y"),
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
        return fig

    MESES_ANTES = 24             # faixa destacada antes do sentinela no gráfico (a mesma do Sankey)

    def figura_com_comorbidades(self, comorbidades, granularidade="mês", rotulos=None, top=5, inicio=None,
                                fim=None, expandir=True):
        """Dois painéis com o mesmo eixo de tempo: em cima a trajetória (como figura_linhas), embaixo
        uma raia por comorbidade (a tabela repo.detalhe("comorbidades", id): data, comorbidade,
        classificacao). Sentinela atravessa os dois painéis e os MESES_ANTES meses antes dele ficam
        sombreados. expandir=True: o eixo cobre também comorbidades fora do período dos eventos."""
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots

        s = self.serie(granularidade, rotulos, top)
        if inicio is not None:
            s = s[s.index >= pd.Timestamp(inicio)]
        if fim is not None:
            s = s[s.index <= pd.Timestamp(fim)]
        comorb = comorbidades.dropna(subset=["data", "comorbidade"])
        nomes = comorb.groupby("comorbidade")["data"].min().sort_values().index.tolist()   # 1ª registrada em cima
        # alturas em pixels: painel de cima, vão (eixo + legenda dos eventos + título de baixo), painel de baixo
        alt_cima, vao, alt_baixo = 330, 140, max(150, 34 * len(nomes) + 50)
        area = alt_cima + vao + alt_baixo
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=vao / area,
                            row_heights=[alt_cima, alt_baixo],
                            subplot_titles=(f"Trajetória — eventos por {granularidade}",
                                            "Comorbidades — data de cada registro"))

        for c in s.columns:
            total = c == "total"
            fig.add_trace(go.Scatter(x=s.index, y=s[c], name=c, mode="lines+markers", legend="legend",
                                     line=dict(width=3 if total else 1.5, color="#444" if total else None,
                                               dash="dot" if total else "solid")), row=1, col=1)

        if len(comorb):
            # raia: linha fina do 1º ao último registro de cada comorbidade
            ext = comorb.groupby("comorbidade")["data"].agg(["min", "max"])
            xs, ys = [], []
            for nome, (ini, fi) in ext.iterrows():
                xs += [ini, fi, None]
                ys += [nome, nome, None]
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="rgba(150,150,150,0.5)", width=6),
                                     hoverinfo="skip", showlegend=False), row=2, col=1)
            sent = self.sentinela
            # cores fora da paleta das linhas de eventos e que não lembram OURO/PRATA (a classificação);
            # cheio = antes do sentinela, vazado = depois
            fases = ([("registrada antes do sentinela", comorb["data"] < sent, "#17becf", "diamond"),
                      ("registrada depois do sentinela", comorb["data"] >= sent, "#d62790", "diamond-open")]
                     if sent is not None else [("comorbidade", pd.Series(True, index=comorb.index), "#17becf", "diamond")])
            for nome, m, cor, simbolo in fases:
                pts = comorb[m]
                if len(pts):
                    fig.add_trace(go.Scatter(
                        x=pts["data"], y=pts["comorbidade"], mode="markers", name=nome, legend="legend2",
                        customdata=pts[["classificacao"]].to_numpy(),
                        marker=dict(symbol=simbolo, size=13, color=cor, line=dict(color=cor, width=2)),
                        hovertemplate="<b>%{y}</b><br>%{x|%d/%m/%Y}<br>classificação: %{customdata[0]}"
                                      "<extra></extra>"), row=2, col=1)

        sent = self.sentinela
        if sent is not None:
            fig.add_vrect(x0=sent - pd.DateOffset(months=self.MESES_ANTES), x1=sent, row="all", col=1,
                          fillcolor="red", opacity=0.06, line_width=0, layer="below")
            fig.add_vline(x=sent, row="all", col=1, line_dash="dash", line_color="red")
            # rótulos dentro do painel de cima (fora dele colidem com o título)
            fig.add_annotation(x=sent, y=0.99, xref="x", yref="y domain", text=" sentinela", showarrow=False,
                               font=dict(color="red"), xanchor="left", yanchor="top")
            fig.add_annotation(x=sent, y=0.91, xref="x", yref="y domain", text=f"◀ {self.MESES_ANTES} meses antes",
                               showarrow=False, font=dict(color="rgba(220,80,80,0.9)", size=11),
                               xanchor="right", yanchor="top")

        # folga de ~1 mês antes do 1º ponto: sem ela, eventos num só mês ficam colados na borda
        x0 = s.index.min() - pd.Timedelta(days=31) if len(s) else (comorb["data"].min() if len(comorb) else None)
        x1 = s.index.max() + pd.Timedelta(days=31) if len(s) else (comorb["data"].max() if len(comorb) else None)
        if expandir and len(comorb):
            x0 = min(x0, comorb["data"].min() - pd.Timedelta(days=31))
            x1 = max(x1, comorb["data"].max() + pd.Timedelta(days=31))
        if x0 is not None:
            fig.update_xaxes(range=[x0, x1])
        fig.update_xaxes(tickformat="%m/%Y" if granularidade == "mês" else "%d/%m/%Y", showticklabels=True,
                         row=1, col=1)
        fig.update_xaxes(tickformat="%m/%Y" if granularidade == "mês" else "%d/%m/%Y", row=2, col=1)
        fig.update_yaxes(title_text="eventos", row=1, col=1)
        fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(nomes)), row=2, col=1)
        fundo_cima = fig.layout.yaxis.domain[0]                      # base do painel de cima
        fig.update_layout(
            height=area + 40 + 90, hovermode="closest", margin=dict(l=10, r=10, t=40, b=90),
            legend=dict(orientation="h", x=0, xanchor="left", y=fundo_cima - 35 / area, yanchor="top",
                        title=dict(text="Eventos: ")),
            legend2=dict(orientation="h", x=0, xanchor="left", y=-35 / area, yanchor="top",
                         title=dict(text="Comorbidades: ")),
        )
        return fig

    def __repr__(self):
        return f"Trajetoria({self.resumo()})"


class RepositorioTrajetorias:
    def __init__(self, pasta=None):
        self.pasta = Path(pasta) if pasta else Config().saida
        self.layout = LayoutSaida(self.pasta)
        if not self.layout.manifesto.exists():
            raise FileNotFoundError(
                f"Sem processamento em {self.pasta}. Rode antes: python main.py processar")
        self.manifesto = json.loads(self.layout.manifesto.read_text(encoding="utf-8"))
        self.n_buckets = int(self.manifesto["config"]["n_buckets"])
        self._pac = None

    def qualidade(self):
        return json.loads(self.layout.qualidade.read_text(encoding="utf-8"))

    def pacientes(self):
        """Tabela de pacientes + `idade_atual`, calculada hoje pela data de nascimento (a coluna
        `idade` da view pessoa é a idade no dia da extração, inclusive de quem já saiu do plano).
        `idade_no_sentinela` é refeita em anos completos (processamentos antigos gravaram com decimal)."""
        if self._pac is None:
            self._pac = pd.read_parquet(self.layout.pacientes)
            if "data_nascimento" in self._pac:
                pos = self._pac.columns.get_loc("data_nascimento") + 1
                self._pac.insert(pos, "idade_atual",
                                 idade_em(self._pac["data_nascimento"], pd.Timestamp.today().normalize()))
                if "sentinela_data" in self._pac:
                    self._pac["idade_no_sentinela"] = idade_em(self._pac["data_nascimento"],
                                                               self._pac["sentinela_data"])
        return self._pac

    def grupos(self):
        """Pacientes por grupo, com % e o significado de cada grupo."""
        from .limpeza import GRUPOS
        g = self.pacientes()["grupo"].value_counts().rename_axis("grupo").to_frame("pacientes")
        g["%"] = (100 * g["pacientes"] / g["pacientes"].sum()).round(1)
        g["significado"] = g.index.map(GRUPOS)
        return g

    def coorte(self, grupo="cancer", tipo=None):
        """ids do grupo, opcionalmente só de um tipo (pulmao, prostata, colorretal)."""
        p = self.pacientes()
        m = p["grupo"].eq(grupo) if grupo else pd.Series(True, index=p.index)
        if tipo:
            m &= p[f"cancer_{tipo}"].fillna(False)
        return p.loc[m, "id_pessoa"].tolist()

    def eventos_paciente(self, id_pessoa):
        arq = self.layout.eventos_bucket(LayoutSaida.bucket_de(id_pessoa, self.n_buckets))
        if not arq.exists():
            return pd.DataFrame(columns=COLUNAS_EVENTO)
        return pd.read_parquet(arq, filters=[("id_pessoa", "==", int(id_pessoa))])

    def trajetoria(self, id_pessoa):
        p = self.pacientes()
        linha = p[p["id_pessoa"] == int(id_pessoa)]
        meta = linha.iloc[0] if len(linha) else pd.Series(dtype=object)
        return Trajetoria(int(id_pessoa), meta, self.eventos_paciente(id_pessoa))

    def detalhe(self, view, id_pessoa):
        """Todas as linhas e colunas de uma dimensão (pessoa, endereco, drg, comorbidades)
        para o paciente."""
        pasta = self.layout.detalhe_bucket(view, LayoutSaida.bucket_de(id_pessoa, self.n_buckets))
        lidas = [pd.read_parquet(a, filters=[("id_pessoa", "==", int(id_pessoa))])
                 for a in sorted(pasta.glob("*.parquet"))]
        partes = [p for p in lidas if len(p)]
        if partes:
            return pd.concat(partes, ignore_index=True)
        return lidas[0] if lidas else pd.DataFrame()       # sem linhas, mas com as colunas da tabela

    def presenca_sankey(self, janelas=None):
        """(id_pessoa, janela, rotulo, n) dos pacientes com sentinela: a base do Sankey.
        Calculada bucket a bucket na 1ª vez e salva em _cache/; refeita quando o
        processamento é refeito ou as janelas mudam."""
        from .sankey import COLUNAS_PRESENCA, JANELAS_PADRAO, presenca_por_janela
        janelas = tuple(janelas or JANELAS_PADRAO)
        arq = self.layout.cache(f"sankey_presenca_{hashlib.sha1(repr(janelas).encode()).hexdigest()[:8]}.parquet")
        if arq.exists() and arq.stat().st_mtime >= self.layout.manifesto.stat().st_mtime:
            return pd.read_parquet(arq)
        pac = self.pacientes()
        sent = pac.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_data"]]
        partes = []
        for b, grupo in sent.groupby(sent["id_pessoa"] % self.n_buckets):
            ev_arq = self.layout.eventos_bucket(b)
            if ev_arq.exists():
                ev = pd.read_parquet(ev_arq, columns=["id_pessoa", "data", "rotulo"],
                                     filters=[("id_pessoa", "in", grupo["id_pessoa"].tolist())])
                partes.append(presenca_por_janela(ev, grupo, janelas))
        partes = [p for p in partes if len(p)]
        pres = (pd.concat(partes, ignore_index=True) if partes
                else pd.DataFrame(columns=COLUNAS_PRESENCA))
        try:
            arq.parent.mkdir(exist_ok=True)
            pres.to_parquet(arq, index=False)
        except OSError:                      # sem permissão de escrita: só não fica salvo
            pass
        return pres

    def eventos_de(self, ids=None, columns=None):
        """Lê só os buckets necessários. ids=None: todos."""
        if ids is None:
            arqs = sorted(self.layout.dir_eventos.glob("bucket=*.parquet"))
            partes = [pd.read_parquet(a, columns=columns) for a in arqs]
        else:
            por_bucket = {}
            for i in ids:
                por_bucket.setdefault(LayoutSaida.bucket_de(i, self.n_buckets), []).append(int(i))
            partes = [pd.read_parquet(self.layout.eventos_bucket(b), columns=columns,
                                      filters=[("id_pessoa", "in", lista)])
                      for b, lista in por_bucket.items() if self.layout.eventos_bucket(b).exists()]
        partes = [p for p in partes if len(p)]
        return (pd.concat(partes, ignore_index=True) if partes
                else pd.DataFrame(columns=columns or COLUNAS_EVENTO))
