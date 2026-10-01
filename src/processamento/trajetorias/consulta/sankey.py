"""Sankey relativo ao sentinela. Em cada janela o paciente aparece pelo evento dominante (o mais frequente); um filtro (janela, rótulo) mantém quem TEVE o evento na janela,
mesmo que não seja o dominante. Filtros se acumulam."""
import pandas as pd

from .repositorio import DIAS_POR_MES

JANELAS_PADRAO = (("-24 a -12m", -24, -12), ("-12 a -6m", -12, -6),
                  ("-6 a -3m", -6, -3), ("-3 a 0m", -3, 0))
SEM_EVENTO = "sem evento"
OUTROS = "outros"
SENTINELA = "sentinela"


class AnaliseSankey:
    def __init__(self, eventos, pacientes, janelas=JANELAS_PADRAO, ignorar=()):
        """Só entram pacientes com sentinela_data. `ignorar`: rótulos a descartar."""
        self.janelas = list(janelas)
        self.ordem = [j[0] for j in self.janelas] + [SENTINELA]
        sent = pacientes.dropna(subset=["sentinela_data"])[
            ["id_pessoa", "sentinela_data", "sentinela_evento", "tipo_cancer"]]
        self.base = set(sent["id_pessoa"].astype("int64"))
        self.sentinela = sent.set_index("id_pessoa")["sentinela_evento"].astype("string")

        ev = eventos[["id_pessoa", "data", "rotulo"]].merge(sent[["id_pessoa", "sentinela_data"]],
                                                            on="id_pessoa")
        ev["data"] = pd.to_datetime(ev["data"])                     # coorte vazia vem sem tipo
        ev["sentinela_data"] = pd.to_datetime(ev["sentinela_data"])
        meses = (ev["data"] - ev["sentinela_data"]).dt.days / DIAS_POR_MES
        ev["janela"] = pd.NA
        for nome, ini, fim in self.janelas:
            ev.loc[(meses >= ini) & (meses < fim), "janela"] = nome
        ev = ev.dropna(subset=["janela"])
        if ignorar:
            ev = ev[~ev["rotulo"].isin(ignorar)]
        self.presenca = (ev.groupby(["id_pessoa", "janela", "rotulo"]).size()
                         .rename("n").reset_index())

    def pacientes(self, filtros=()):
        """ids que satisfazem TODOS os filtros [(janela, rotulo), ...]."""
        ids = set(self.base)
        for janela, rotulo in filtros:
            if janela == SENTINELA:
                ids &= set(self.sentinela[self.sentinela == rotulo].index)
            else:
                p = self.presenca
                ids &= set(p.loc[(p["janela"] == janela) & (p["rotulo"] == rotulo), "id_pessoa"])
        return ids

    def ranking(self, filtros=(), top=10):
        """Por janela: rótulos mais frequentes (nº e % de pacientes que tiveram)."""
        ids = self.pacientes(filtros)
        p = self.presenca[self.presenca["id_pessoa"].isin(ids)]
        r = (p.groupby(["janela", "rotulo"])["id_pessoa"].nunique().rename("pacientes")
             .reset_index())
        r["pct"] = (100 * r["pacientes"] / max(1, len(ids))).round(1)
        r["janela"] = pd.Categorical(r["janela"], categories=self.ordem, ordered=True)
        r = r.sort_values(["janela", "pacientes"], ascending=[True, False])
        return r.groupby("janela", observed=True).head(top).reset_index(drop=True)

    def dominantes(self, filtros=()):
        """Matriz paciente x janela com o evento dominante (ou 'sem evento')."""
        ids = sorted(self.pacientes(filtros))
        p = self.presenca[self.presenca["id_pessoa"].isin(ids)]
        dom = (p.sort_values(["id_pessoa", "janela", "n", "rotulo"],
                             ascending=[True, True, False, True], kind="stable")
               .drop_duplicates(["id_pessoa", "janela"])
               .pivot(index="id_pessoa", columns="janela", values="rotulo"))
        dom = dom.reindex(index=ids, columns=[j[0] for j in self.janelas]).fillna(SEM_EVENTO)
        dom[SENTINELA] = self.sentinela.reindex(ids).fillna(SEM_EVENTO).to_numpy()
        return dom

    def fluxos(self, filtros=(), top_k=8):
        """Nó = (janela, rótulo); fora do top_k da janela vira 'outros'."""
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

        # na coluna: maiores em cima, 'outros'/'sem evento' embaixo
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
