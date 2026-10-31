"""Sankey relative to the sentinel. In each window the patient appears by the dominant event
(the most frequent); a filter (window, label) keeps who HAD the event in the window, even if it
is not the dominant one. Filters add up.

The base is the "presence" (id_pessoa, janela, rotulo, n): small next to the events, computed
once (sankey_presence). Filters only pick patients, so the dominant event of each patient is
computed once and reused. Window names and labels are what the app shows (Portuguese)."""
import hashlib

import pandas as pd

from trajectories.core.query.repository import DAYS_PER_MONTH

DEFAULT_WINDOWS = (("-24 a -12m", -24, -12), ("-12 a -6m", -12, -6),
                   ("-6 a -3m", -6, -3), ("-3 a 0m", -3, 0))
NO_EVENT = "sem evento"
# Groups the events outside the window's top_k. Not to be confused with "outros: <tipo>" labels
# (items no rule classified).
OTHERS = "demais eventos"
SENTINEL = "sentinela"
PRESENCE_COLUMNS = ["id_pessoa", "janela", "rotulo", "n"]


def presence_per_window(events, patients, windows=DEFAULT_WINDOWS):
    """Events -> (id_pessoa, janela, rotulo, n) of the patients with sentinela_data."""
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
    """(id_pessoa, janela, rotulo, n) of the repository's patients with a sentinel: the Sankey base.
    Computed bucket by bucket the 1st time and saved in _cache/; redone when the processing is
    redone or the windows change."""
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
    except OSError:                      # no write permission: it just is not saved
        pass
    return pres


class SankeyAnalysis:
    def __init__(self, events, patients, windows=DEFAULT_WINDOWS, ignore=()):
        """Only patients with sentinela_data enter. `ignore`: labels to drop."""
        self._start(presence_per_window(events, patients, windows), patients, windows, ignore)

    @classmethod
    def from_presence(cls, presence, patients, windows=DEFAULT_WINDOWS, ignore=()):
        """Without reading the events again. `patients` defines the cohort (e.g. only lung)."""
        obj = cls.__new__(cls)
        obj._start(presence, patients, windows, ignore)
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
        self._per_event = None           # (window, label) -> ids
        self._dom = None                 # dominant event of all patients of the base
        self._cache = {}

    def _ids_with(self, window, label):
        if self._per_event is None:
            self._per_event = self.presence.groupby(["janela", "rotulo"])["id_pessoa"].agg(set).to_dict()
        return self._per_event.get((window, label), set())

    def patients(self, filters=()):
        """ids that satisfy ALL filters [(window, label), ...]."""
        ids = set(self.base)
        for window, label in filters:
            if window == SENTINEL:
                ids &= set(self.sentinel[self.sentinel == label].index)
            else:
                ids &= self._ids_with(window, label)
        return ids

    @property
    def nearest_windows(self):
        """Window names from the nearest to the sentinel to the farthest."""
        return [w[0] for w in sorted(self.windows, key=lambda w: -w[2])]

    def ranking(self, filters=(), top=10):
        """Per window (nearest to the sentinel first): most frequent labels, with number and % of
        patients who had them. top=None: all labels."""
        key = ("ranking", tuple(filters), top)
        if key in self._cache:
            return self._cache[key].copy()
        ids = self.patients(filters)
        p = self.presence if not filters else self.presence[self.presence["id_pessoa"].isin(ids)]
        # presence has 1 row per (patient, window, label): counting rows = counting patients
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
        """Number of patients per sentinel event, among those who satisfy the filters."""
        ids = self.patients(filters)
        return self.sentinel[self.sentinel.index.isin(ids)].value_counts()

    def _base_dominants(self):
        if self._dom is None:
            ids = sorted(self.base)
            dom = (self.presence.sort_values(["id_pessoa", "janela", "n", "rotulo"],
                                             ascending=[True, True, False, True], kind="stable")
                   .drop_duplicates(["id_pessoa", "janela"])
                   .pivot(index="id_pessoa", columns="janela", values="rotulo"))
            dom = dom.reindex(index=ids, columns=[w[0] for w in self.windows]).fillna(NO_EVENT)
            dom[SENTINEL] = self.sentinel.reindex(ids).fillna(NO_EVENT).to_numpy()
            self._dom = dom
        return self._dom

    def dominants(self, filters=()):
        """Patient x window matrix with the dominant event (or 'sem evento')."""
        dom = self._base_dominants()
        return dom.loc[sorted(self.patients(filters))].copy() if filters else dom.copy()

    def flows(self, filters=(), top_k=8):
        """Node = (window, label); outside the window's top_k it becomes 'demais eventos'."""
        dom = self.dominants(filters)
        if dom.empty:
            return pd.DataFrame(columns=["janela", "rotulo"]), pd.DataFrame(
                columns=["origem", "destino", "pacientes"])
        for c in dom.columns:
            top = dom[c][dom[c] != NO_EVENT].value_counts().index[:top_k]
            dom[c] = dom[c].where(dom[c].isin(top) | (dom[c] == NO_EVENT), OTHERS)
        nodes = pd.DataFrame([(c, r) for c in dom.columns for r in sorted(dom[c].unique())],
                             columns=["janela", "rotulo"])
        idx = {(w, r): i for i, (w, r) in enumerate(zip(nodes["janela"], nodes["rotulo"]))}
        links = []
        for a, b in zip(dom.columns[:-1], dom.columns[1:]):
            counts = dom.groupby([a, b]).size()
            for (ra, rb), n in counts.items():
                links.append((idx[(a, ra)], idx[(b, rb)], int(n)))
        return nodes, pd.DataFrame(links, columns=["origem", "destino", "pacientes"])

    @staticmethod
    def _colors(labels):
        """The same event has the same color in every window."""
        from plotly import colors
        palette = colors.qualitative.Plotly + colors.qualitative.D3 + colors.qualitative.Set2
        fixed = {NO_EVENT: "#c8c8c8", OTHERS: "#9e9e9e"}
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
        title = title or f"Antes do diagnóstico — {n:,} pacientes | {sub}"
        if nodes.empty:
            return go.Figure().update_layout(title=title + " (sem dados)", height=300)

        size = (links.groupby("origem")["pacientes"].sum()
                .combine(links.groupby("destino")["pacientes"].sum(), max, fill_value=0))
        nodes = nodes.assign(pacientes=size.reindex(nodes.index).fillna(0).astype(int))

        # in the column: largest on top, 'demais eventos'/'sem evento' at the bottom
        cols = list(dict.fromkeys(nodes["janela"]))
        xpos = {c: 0.001 + 0.998 * i / max(1, len(cols) - 1) for i, c in enumerate(cols)}
        nodes["x"] = nodes["janela"].map(xpos)
        nodes["y"] = 0.5
        for c in cols:
            sel = nodes[nodes["janela"] == c].copy()
            sel["_special"] = sel["rotulo"].isin([OTHERS, NO_EVENT])
            sel = sel.sort_values(["_special", "pacientes"], ascending=[True, False])
            total = max(1, sel["pacientes"].sum())
            middle = (sel["pacientes"].cumsum() - sel["pacientes"] / 2) / total
            nodes.loc[sel.index, "y"] = (0.04 + 0.88 * middle).to_numpy()   # slack for pad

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
                customdata=list(zip(nodes["janela"], pct)),
                hovertemplate="<b>%{label}</b><br>%{customdata[0]}<br>"
                              "%{value} (%{customdata[1]}%)<extra></extra>",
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
