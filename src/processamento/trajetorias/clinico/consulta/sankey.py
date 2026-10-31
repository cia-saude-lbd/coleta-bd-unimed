"""Sankey relativo ao sentinela. Em cada janela o paciente aparece pelo evento dominante
(o mais frequente); um filtro (janela, rótulo) mantém quem TEVE o evento na janela,
mesmo que não seja o dominante. Filtros se acumulam.

A base é a "presença" (id_pessoa, janela, rotulo, n): pequena perto dos eventos, calculada
uma vez (RepositorioTrajetorias.presenca_sankey). Os filtros só escolhem pacientes, então o
evento dominante de cada paciente é calculado uma vez e reaproveitado."""
import pandas as pd

from .repositorio import DIAS_POR_MES

JANELAS_PADRAO = (("-24 a -12m", -24, -12), ("-12 a -6m", -12, -6),
                  ("-6 a -3m", -6, -3), ("-3 a 0m", -3, 0))
SEM_EVENTO = "sem evento"
# Agrupa os eventos fora do top_k da janela. Não confundir com rótulos "outros: <tipo>"
# (itens que nenhuma regra classificou).
OUTROS = "demais eventos"
SENTINELA = "sentinela"
COLUNAS_PRESENCA = ["id_pessoa", "janela", "rotulo", "n"]


def presenca_por_janela(eventos, pacientes, janelas=JANELAS_PADRAO):
    """Eventos -> (id_pessoa, janela, rotulo, n) dos pacientes com sentinela_data."""
    sent = pacientes.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_data"]]
    ev = eventos[["id_pessoa", "data", "rotulo"]].merge(sent, on="id_pessoa")
    if ev.empty:
        return pd.DataFrame(columns=COLUNAS_PRESENCA)
    meses = (pd.to_datetime(ev["data"]) - pd.to_datetime(ev["sentinela_data"])).dt.days / DIAS_POR_MES
    ev["janela"] = pd.NA
    for nome, ini, fim in janelas:
        ev.loc[(meses >= ini) & (meses < fim), "janela"] = nome
    ev = ev.dropna(subset=["janela"])
    return ev.groupby(["id_pessoa", "janela", "rotulo"]).size().rename("n").reset_index()


class AnaliseSankey:
    def __init__(self, eventos, pacientes, janelas=JANELAS_PADRAO, ignorar=()):
        """Só entram pacientes com sentinela_data. `ignorar`: rótulos a descartar."""
        self._iniciar(presenca_por_janela(eventos, pacientes, janelas), pacientes, janelas, ignorar)

    @classmethod
    def da_presenca(cls, presenca, pacientes, janelas=JANELAS_PADRAO, ignorar=()):
        """Sem reler eventos. `pacientes` define a coorte (ex.: só pulmão)."""
        obj = cls.__new__(cls)
        obj._iniciar(presenca, pacientes, janelas, ignorar)
        return obj

    def _iniciar(self, presenca, pacientes, janelas, ignorar):
        self.janelas = list(janelas)
        self.ordem = [j[0] for j in self.janelas] + [SENTINELA]
        sent = pacientes.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_evento"]]
        self.base = set(sent["id_pessoa"].astype("int64"))
        self.sentinela = sent.set_index("id_pessoa")["sentinela_evento"].astype("string")
        p = presenca[presenca["id_pessoa"].isin(self.base)]
        if ignorar:
            p = p[~p["rotulo"].isin(ignorar)]
        self.presenca = p.reset_index(drop=True)
        self._por_evento = None          # (janela, rotulo) -> ids
        self._dom = None                 # evento dominante de todos os pacientes da base
        self._cache = {}

    def _ids_com(self, janela, rotulo):
        if self._por_evento is None:
            self._por_evento = self.presenca.groupby(["janela", "rotulo"])["id_pessoa"].agg(set).to_dict()
        return self._por_evento.get((janela, rotulo), set())

    def pacientes(self, filtros=()):
        """ids que satisfazem TODOS os filtros [(janela, rotulo), ...]."""
        ids = set(self.base)
        for janela, rotulo in filtros:
            if janela == SENTINELA:
                ids &= set(self.sentinela[self.sentinela == rotulo].index)
            else:
                ids &= self._ids_com(janela, rotulo)
        return ids

    @property
    def janelas_proximas(self):
        """Nomes das janelas da mais próxima do sentinela para a mais distante."""
        return [j[0] for j in sorted(self.janelas, key=lambda j: -j[2])]

    def ranking(self, filtros=(), top=10):
        """Por janela (mais próxima do sentinela primeiro): rótulos mais frequentes, com nº e %
        de pacientes que tiveram. top=None: todos os rótulos."""
        chave = ("ranking", tuple(filtros), top)
        if chave in self._cache:
            return self._cache[chave].copy()
        ids = self.pacientes(filtros)
        p = self.presenca if not filtros else self.presenca[self.presenca["id_pessoa"].isin(ids)]
        # presença tem 1 linha por (paciente, janela, rótulo): contar linhas = contar pacientes
        r = p.groupby(["janela", "rotulo"]).size().rename("pacientes").reset_index()
        r["pct"] = (100 * r["pacientes"] / max(1, len(ids))).round(1)
        r["janela"] = pd.Categorical(r["janela"], categories=self.janelas_proximas, ordered=True)
        r = r.sort_values(["janela", "pacientes", "rotulo"], ascending=[True, False, True])
        if top is not None:
            r = r.groupby("janela", observed=True).head(top)
        r = r.reset_index(drop=True)
        self._cache[chave] = r
        return r.copy()

    def sentinelas(self, filtros=()):
        """Nº de pacientes por evento sentinela, entre os que satisfazem os filtros."""
        ids = self.pacientes(filtros)
        return self.sentinela[self.sentinela.index.isin(ids)].value_counts()

    def _dominantes_base(self):
        if self._dom is None:
            ids = sorted(self.base)
            dom = (self.presenca.sort_values(["id_pessoa", "janela", "n", "rotulo"],
                                             ascending=[True, True, False, True], kind="stable")
                   .drop_duplicates(["id_pessoa", "janela"])
                   .pivot(index="id_pessoa", columns="janela", values="rotulo"))
            dom = dom.reindex(index=ids, columns=[j[0] for j in self.janelas]).fillna(SEM_EVENTO)
            dom[SENTINELA] = self.sentinela.reindex(ids).fillna(SEM_EVENTO).to_numpy()
            self._dom = dom
        return self._dom

    def dominantes(self, filtros=()):
        """Matriz paciente x janela com o evento dominante (ou 'sem evento')."""
        dom = self._dominantes_base()
        return dom.loc[sorted(self.pacientes(filtros))].copy() if filtros else dom.copy()

    def fluxos(self, filtros=(), top_k=8):
        """Nó = (janela, rótulo); fora do top_k da janela vira 'demais eventos'."""
        dom = self.dominantes(filtros)
        if dom.empty:
            return pd.DataFrame(columns=["janela", "rotulo"]), pd.DataFrame(
                columns=["origem", "destino", "pacientes"])
        for c in dom.columns:
            top = dom[c][dom[c] != SEM_EVENTO].value_counts().index[:top_k]
            dom[c] = dom[c].where(dom[c].isin(top) | (dom[c] == SEM_EVENTO), OUTROS)
        nos = pd.DataFrame([(c, r) for c in dom.columns for r in sorted(dom[c].unique())],
                           columns=["janela", "rotulo"])
        idx = {(j, r): i for i, (j, r) in enumerate(zip(nos["janela"], nos["rotulo"]))}
        links = []
        for a, b in zip(dom.columns[:-1], dom.columns[1:]):
            cont = dom.groupby([a, b]).size()
            for (ra, rb), n in cont.items():
                links.append((idx[(a, ra)], idx[(b, rb)], int(n)))
        return nos, pd.DataFrame(links, columns=["origem", "destino", "pacientes"])

    @staticmethod
    def _cores(rotulos):
        """O mesmo evento tem a mesma cor em todas as janelas."""
        from plotly import colors
        paleta = colors.qualitative.Plotly + colors.qualitative.D3 + colors.qualitative.Set2
        fixos = {SEM_EVENTO: "#c8c8c8", OUTROS: "#9e9e9e"}
        livres = sorted(r for r in set(rotulos) if r not in fixos)
        mapa = {r: colors.convert_colors_to_same_type(paleta[i % len(paleta)], "rgb")[0][0]
                for i, r in enumerate(livres)}
        mapa.update({k: colors.convert_colors_to_same_type(v, "rgb")[0][0] for k, v in fixos.items()})
        return mapa

    @staticmethod
    def _rgba(rgb, alfa):
        return rgb.replace("rgb(", "rgba(").replace(")", f", {alfa})")

    def figura(self, filtros=(), top_k=8, titulo=None, altura=650):
        chave = ("figura", tuple(filtros), top_k, titulo, altura)
        if chave not in self._cache:
            self._cache[chave] = self._figura(filtros, top_k, titulo, altura)
        return self._cache[chave]

    def _figura(self, filtros, top_k, titulo, altura):
        import plotly.graph_objects as go
        nos, links = self.fluxos(filtros, top_k)
        n = len(self.pacientes(filtros))
        sub = " → ".join(f"{j}: {r}" for j, r in filtros) or "base completa"
        titulo = titulo or f"Antes do diagnóstico — {n:,} pacientes | {sub}"
        if nos.empty:
            return go.Figure().update_layout(title=titulo + " (sem dados)", height=300)

        tam = (links.groupby("origem")["pacientes"].sum()
               .combine(links.groupby("destino")["pacientes"].sum(), max, fill_value=0))
        nos = nos.assign(pacientes=tam.reindex(nos.index).fillna(0).astype(int))

        # na coluna: maiores em cima, 'demais eventos'/'sem evento' embaixo
        cols = list(dict.fromkeys(nos["janela"]))
        xpos = {c: 0.001 + 0.998 * i / max(1, len(cols) - 1) for i, c in enumerate(cols)}
        nos["x"] = nos["janela"].map(xpos)
        nos["y"] = 0.5
        for c in cols:
            sel = nos[nos["janela"] == c].copy()
            sel["_esp"] = sel["rotulo"].isin([OUTROS, SEM_EVENTO])
            sel = sel.sort_values(["_esp", "pacientes"], ascending=[True, False])
            total = max(1, sel["pacientes"].sum())
            meio = (sel["pacientes"].cumsum() - sel["pacientes"] / 2) / total
            nos.loc[sel.index, "y"] = (0.04 + 0.88 * meio).to_numpy()   # folga p/ pad

        cor = self._cores(nos["rotulo"])
        cor_no = nos["rotulo"].map(cor)
        pct = (100 * nos["pacientes"] / max(1, n)).round(1)
        fig = go.Figure(go.Sankey(
            arrangement="snap",
            valueformat=",d",
            valuesuffix=" pacientes",
            node=dict(
                label=nos["rotulo"], x=nos["x"], y=nos["y"],
                color=cor_no, pad=14, thickness=18,
                line=dict(color="rgba(0,0,0,0.25)", width=0.5),
                customdata=list(zip(nos["janela"], pct)),
                hovertemplate="<b>%{label}</b><br>%{customdata[0]}<br>"
                              "%{value} (%{customdata[1]}%)<extra></extra>",
            ),
            link=dict(
                source=links["origem"], target=links["destino"], value=links["pacientes"],
                color=[self._rgba(cor_no.iloc[o], 0.35) for o in links["origem"]],
                customdata=[f"{nos['janela'].iloc[o]}: {nos['rotulo'].iloc[o]} → "
                            f"{nos['janela'].iloc[d]}: {nos['rotulo'].iloc[d]}"
                            for o, d in zip(links["origem"], links["destino"])],
                hovertemplate="%{customdata}<br>%{value}<extra></extra>",
            ),
        ))
        fig.update_layout(
            title=dict(text=titulo, x=0.01),
            font=dict(size=12),
            height=altura,
            margin=dict(l=10, r=10, t=90, b=25),
            annotations=[dict(x=xpos[c], y=1.06, xref="paper", yref="paper", text=f"<b>{c}</b>",
                              showarrow=False, font=dict(size=13),
                              xanchor="left" if i == 0 else "right" if i == len(cols) - 1 else "center")
                         for i, c in enumerate(cols)],
        )
        return fig
