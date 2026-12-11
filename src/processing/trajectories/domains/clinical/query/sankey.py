"""Sankey relativo à sentinela. Em cada janela o paciente aparece pelo evento dominante
(o mais frequente); um filtro (janela, rótulo) mantém quem TEVE o evento na janela, mesmo que não
seja o dominante. Os filtros se somam.

A base é a "presença" (id_pessoa, janela, rotulo, n): pequena perto dos eventos, calculada
uma vez (sankey_presence). Os filtros só escolhem pacientes, então o evento dominante de cada
paciente é calculado uma vez e reaproveitado. Nomes de janela e rótulos são os que o app mostra."""
import hashlib

import pandas as pd

from trajectories.core.build.categories import label_category
from trajectories.core.formatting import PLOTLY_SEPARATORS, thousands
from trajectories.core.query.repository import DAYS_PER_MONTH

DEFAULT_WINDOWS = (("-24 a -12m", -24, -12), ("-12 a -6m", -12, -6),
                   ("-6 a -3m", -6, -3), ("-3 a 0m", -3, 0))
NO_EVENT = "sem evento"
# Agrupa os eventos fora do top_k da janela. Não confundir com os rótulos "outros: <tipo>"
# (itens que nenhuma regra classificou).
OTHERS = "demais eventos"
SENTINEL = "sentinela"
PRESENCE_COLUMNS = ["id_pessoa", "janela", "rotulo", "n"]
NO_CATEGORY = "sem categoria"


def presence_by_category(presence, categories):
    """A presença com a categoria no lugar do rótulo (a coluna continua `rotulo`): n = soma dos eventos
    dos rótulos da categoria. O Sankey e os filtros passam a ser por categoria."""
    if presence.empty:
        return presence
    cat = label_category(presence["rotulo"], categories).fillna(NO_CATEGORY).to_numpy()
    return (presence.assign(rotulo=cat).groupby(["id_pessoa", "janela", "rotulo"], as_index=False)["n"].sum()
            [PRESENCE_COLUMNS])


def sentinel_by_category(patients, categories):
    """sentinela_evento trocado pela categoria do rótulo (o que não é rótulo, ex.: "CID de câncer", fica)."""
    ev = patients["sentinela_evento"].astype("string")
    return patients.assign(sentinela_evento=label_category(ev, categories).fillna(ev).to_numpy())


def presence_per_window(events, patients, windows=DEFAULT_WINDOWS):
    """Eventos -> (id_pessoa, janela, rotulo, n) dos pacientes com sentinela_data."""
    sent = patients.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_data"]]
    ev = events[["id_pessoa", "data", "rotulo"]].merge(sent, on="id_pessoa")
    if ev.empty:
        return pd.DataFrame(columns=PRESENCE_COLUMNS)
    months = (pd.to_datetime(ev["data"]) - pd.to_datetime(ev["sentinela_data"])).dt.days / DAYS_PER_MONTH
    ev["janela"] = pd.NA
    for name, start, end in windows:
        ev.loc[(months >= start) & (months < end), "janela"] = name
    ev = ev.dropna(subset=["janela"])
    return ev.groupby(["id_pessoa", "janela", "rotulo"]).size().rename("n").reset_index()


def sankey_presence(repo, windows=None):
    """(id_pessoa, janela, rotulo, n) dos pacientes do repositório com sentinela: a base do Sankey.
    Calculada bucket a bucket na 1ª vez e gravada em _cache/; refeita quando o processamento é
    refeito ou as janelas mudam."""
    windows = tuple(windows or DEFAULT_WINDOWS)
    f = repo.layout.cache(f"sankey_presenca_{hashlib.sha1(repr(windows).encode()).hexdigest()[:8]}.parquet")
    if f.exists() and f.stat().st_mtime >= repo.layout.manifest.stat().st_mtime:
        return pd.read_parquet(f)
    pat = repo.patients()
    sent = pat.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_data"]]
    parts = []
    for b, group in sent.groupby(sent["id_pessoa"] % repo.n_buckets):
        ev_file = repo.layout.items_bucket(b)
        if ev_file.exists():
            ev = pd.read_parquet(ev_file, columns=["id_pessoa", "data", "rotulo"],
                                 filters=[("id_pessoa", "in", group["id_pessoa"].tolist())])
            parts.append(presence_per_window(ev, group, windows))
    parts = [p for p in parts if len(p)]
    pres = (pd.concat(parts, ignore_index=True) if parts
            else pd.DataFrame(columns=PRESENCE_COLUMNS))
    try:
        f.parent.mkdir(exist_ok=True)
        pres.to_parquet(f, index=False)
    except OSError:                      # sem permissão de escrita: só não grava
        pass
    return pres


class SankeyAnalysis:
    # rótulos especiais (a subclasse dos prestadores troca: "sem prestador", "demais prestadores")
    NO_EVENT = NO_EVENT
    OTHERS = OTHERS
    label_colors = {}    # rótulo -> cor fixa (ex.: as cores das categorias)
    notes = {}           # rótulo -> texto extra na dica do nó (ex.: a categoria do rótulo)

    def __init__(self, events, patients, windows=DEFAULT_WINDOWS, ignore=()):
        """Só entram pacientes com sentinela_data. `ignore`: rótulos a descartar."""
        self._start(presence_per_window(events, patients, windows), patients, windows, ignore)

    @classmethod
    def from_presence(cls, presence, patients, windows=DEFAULT_WINDOWS, ignore=(), colors=None, notes=None):
        """Sem ler os eventos de novo. `patients` define a coorte (ex.: só pulmão). `colors`: cor fixa
        por rótulo; `notes`: texto extra na dica de cada nó."""
        obj = cls.__new__(cls)
        obj._start(presence, patients, windows, ignore)
        obj.label_colors, obj.notes = dict(colors or {}), dict(notes or {})
        return obj

    def _start(self, presence, patients, windows, ignore):
        self.windows = list(windows)
        self.order = [w[0] for w in self.windows] + [SENTINEL]
        sent = patients.dropna(subset=["sentinela_data"])[["id_pessoa", "sentinela_evento"]]
        self.base = set(sent["id_pessoa"].astype("int64"))
        self.sentinel = sent.set_index("id_pessoa")["sentinela_evento"].astype("string")
        p = presence[presence["id_pessoa"].isin(self.base)]
        if ignore:
            p = p[~p["rotulo"].isin(ignore)]
        self.presence = p.reset_index(drop=True)
        self._per_event = None           # (janela, rótulo) -> ids
        self._dom = None                 # evento dominante de todos os pacientes da base
        self._cache = {}

    def _ids_with(self, window, label):
        if self._per_event is None:
            self._per_event = self.presence.groupby(["janela", "rotulo"])["id_pessoa"].agg(set).to_dict()
        return self._per_event.get((window, label), set())

    def patients(self, filters=()):
        """ids que satisfazem TODOS os filtros [(janela, rótulo), ...]."""
        ids = set(self.base)
        for window, label in filters:
            if window == SENTINEL:
                ids &= set(self.sentinel[self.sentinel == label].index)
            else:
                ids &= self._ids_with(window, label)
        return ids

    @property
    def nearest_windows(self):
        """Nomes das janelas da mais próxima da sentinela à mais distante."""
        return [w[0] for w in sorted(self.windows, key=lambda w: -w[2])]

    def ranking(self, filters=(), top=10):
        """Por janela (a mais próxima da sentinela primeiro): rótulos mais frequentes, com número e %
        de pacientes que os tiveram. top=None: todos os rótulos."""
        key = ("ranking", tuple(filters), top)
        if key in self._cache:
            return self._cache[key].copy()
        ids = self.patients(filters)
        p = self.presence if not filters else self.presence[self.presence["id_pessoa"].isin(ids)]
        # a presença tem 1 linha por (paciente, janela, rótulo): contar linhas = contar pacientes
        r = p.groupby(["janela", "rotulo"]).size().rename("pacientes").reset_index()
        r["pct"] = (100 * r["pacientes"] / max(1, len(ids))).round(1)
        r["janela"] = pd.Categorical(r["janela"], categories=self.nearest_windows, ordered=True)
        r = r.sort_values(["janela", "pacientes", "rotulo"], ascending=[True, False, True])
        if top is not None:
            r = r.groupby("janela", observed=True).head(top)
        r = r.reset_index(drop=True)
        self._cache[key] = r
        return r.copy()

    def sentinels(self, filters=()):
        """Número de pacientes por evento sentinela, entre os que satisfazem os filtros."""
        ids = self.patients(filters)
        return self.sentinel[self.sentinel.index.isin(ids)].value_counts()

    def _base_dominants(self):
        if self._dom is None:
            ids = sorted(self.base)
            dom = (self.presence.sort_values(["id_pessoa", "janela", "n", "rotulo"],
                                             ascending=[True, True, False, True], kind="stable")
                   .drop_duplicates(["id_pessoa", "janela"])
                   .pivot(index="id_pessoa", columns="janela", values="rotulo"))
            dom = dom.reindex(index=ids, columns=[w[0] for w in self.windows]).fillna(self.NO_EVENT)
            dom[SENTINEL] = self.sentinel.reindex(ids).fillna(self.NO_EVENT).to_numpy()
            self._dom = dom
        return self._dom

    def dominants(self, filters=()):
        """Matriz paciente x janela com o evento dominante (ou 'sem evento')."""
        dom = self._base_dominants()
        return dom.loc[sorted(self.patients(filters))].copy() if filters else dom.copy()

    def flows(self, filters=(), top_k=8):
        """Nó = (janela, rótulo); fora do top_k da janela vira 'demais eventos'."""
        dom = self.dominants(filters)
        if dom.empty:
            return pd.DataFrame(columns=["janela", "rotulo"]), pd.DataFrame(
                columns=["origem", "destino", "pacientes"])
        for c in dom.columns:
            top = dom[c][dom[c] != self.NO_EVENT].value_counts().index[:top_k]
            dom[c] = dom[c].where(dom[c].isin(top) | (dom[c] == self.NO_EVENT), self.OTHERS)
        nodes = pd.DataFrame([(c, r) for c in dom.columns for r in sorted(dom[c].unique())],
                             columns=["janela", "rotulo"])
        idx = {(w, r): i for i, (w, r) in enumerate(zip(nodes["janela"], nodes["rotulo"]))}
        links = []
        for a, b in zip(dom.columns[:-1], dom.columns[1:]):
            counts = dom.groupby([a, b]).size()
            for (ra, rb), n in counts.items():
                links.append((idx[(a, ra)], idx[(b, rb)], int(n)))
        return nodes, pd.DataFrame(links, columns=["origem", "destino", "pacientes"])

    def _colors(self, labels):
        """O mesmo evento tem a mesma cor em todas as janelas."""
        from plotly import colors
        palette = colors.qualitative.Plotly + colors.qualitative.D3 + colors.qualitative.Set2
        fixed = {self.NO_EVENT: "#c8c8c8", self.OTHERS: "#9e9e9e", **self.label_colors}
        free = sorted(r for r in set(labels) if r not in fixed)
        lookup = {r: colors.convert_colors_to_same_type(palette[i % len(palette)], "rgb")[0][0]
                  for i, r in enumerate(free)}
        lookup.update({k: colors.convert_colors_to_same_type(v, "rgb")[0][0] for k, v in fixed.items()})
        return lookup

    @staticmethod
    def _rgba(rgb, alpha):
        return rgb.replace("rgb(", "rgba(").replace(")", f", {alpha})")

    def figure(self, filters=(), top_k=8, title=None, height=650):
        key = ("figure", tuple(filters), top_k, title, height)
        if key not in self._cache:
            self._cache[key] = self._figure(filters, top_k, title, height)
        return self._cache[key]

    def _figure(self, filters, top_k, title, height):
        import plotly.graph_objects as go
        nodes, links = self.flows(filters, top_k)
        n = len(self.patients(filters))
        sub = " → ".join(f"{w}: {r}" for w, r in filters) or "base completa"
        title = title or f"Antes do diagnóstico — {thousands(n)} pacientes | {sub}"
        if nodes.empty:
            return go.Figure().update_layout(title=title + " (sem dados)", height=300)

        size = (links.groupby("origem")["pacientes"].sum()
                .combine(links.groupby("destino")["pacientes"].sum(), max, fill_value=0))
        nodes = nodes.assign(pacientes=size.reindex(nodes.index).fillna(0).astype(int))

        # na coluna: maiores em cima, 'demais eventos'/'sem evento' embaixo
        cols = list(dict.fromkeys(nodes["janela"]))
        xpos = {c: 0.001 + 0.998 * i / max(1, len(cols) - 1) for i, c in enumerate(cols)}
        nodes["x"] = nodes["janela"].map(xpos)
        nodes["y"] = 0.5
        for c in cols:
            sel = nodes[nodes["janela"] == c].copy()
            sel["_special"] = sel["rotulo"].isin([self.OTHERS, self.NO_EVENT])
            sel = sel.sort_values(["_special", "pacientes"], ascending=[True, False])
            total = max(1, sel["pacientes"].sum())
            middle = (sel["pacientes"].cumsum() - sel["pacientes"] / 2) / total
            nodes.loc[sel.index, "y"] = (0.04 + 0.88 * middle).to_numpy()   # folga para o pad

        color = self._colors(nodes["rotulo"])
        node_color = nodes["rotulo"].map(color)
        pct = (100 * nodes["pacientes"] / max(1, n)).round(1)
        fig = go.Figure(go.Sankey(
            arrangement="snap",
            valueformat=",d",
            valuesuffix=" pacientes",
            node=dict(
                label=nodes["rotulo"], x=nodes["x"], y=nodes["y"],
                color=node_color, pad=14, thickness=18,
                line=dict(color="rgba(0,0,0,0.25)", width=0.5),
                customdata=list(zip(nodes["janela"], pct,
                                    nodes["rotulo"].map(lambda r: f"{self.notes[r]}<br>" if r in self.notes else ""))),
                hovertemplate="<b>%{label}</b><br>%{customdata[2]}%{customdata[0]}<br>"
                              "%{value} (%{customdata[1]:.1f}%)<extra></extra>",
            ),
            link=dict(
                source=links["origem"], target=links["destino"], value=links["pacientes"],
                color=[self._rgba(node_color.iloc[o], 0.35) for o in links["origem"]],
                customdata=[f"{nodes['janela'].iloc[o]}: {nodes['rotulo'].iloc[o]} → "
                            f"{nodes['janela'].iloc[d]}: {nodes['rotulo'].iloc[d]}"
                            for o, d in zip(links["origem"], links["destino"])],
                hovertemplate="%{customdata}<br>%{value}<extra></extra>",
            ),
        ))
        fig.update_layout(
            separators=PLOTLY_SEPARATORS,
            title=dict(text=title, x=0.01),
            font=dict(size=12),
            height=height,
            margin=dict(l=10, r=10, t=90, b=25),
            annotations=[dict(x=xpos[c], y=1.06, xref="paper", yref="paper", text=f"<b>{c}</b>",
                              showarrow=False, font=dict(size=13),
                              xanchor="left" if i == 0 else "right" if i == len(cols) - 1 else "center")
                         for i, c in enumerate(cols)],
        )
        return fig
