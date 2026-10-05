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

    def relativa(self):
        """Eventos com `mes_relativo_sentinela`: mês inteiro relativo ao sentinela. 0 = do dia do
        sentinela até 30 dias depois; 1 = 30 a 60 dias depois; -1 = nos 30 dias antes."""
        ev = self.eventos.copy()
        s = self.sentinela
        ev["mes_relativo_sentinela"] = (np.floor((ev["data"] - s).dt.days / DIAS_POR_MES).astype("Int64")
                                     if s else pd.NA)
        return ev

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
        partes = [pd.read_parquet(a, filters=[("id_pessoa", "==", int(id_pessoa))])
                  for a in sorted(pasta.glob("*.parquet"))]
        partes = [p for p in partes if len(p)]
        return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()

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
