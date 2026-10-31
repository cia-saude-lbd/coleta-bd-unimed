"""Cleaning summary, the same for both processings: reads qualidade.json + manifesto.json and organizes
them in tables (column names and descriptions are what the apps show, in Portuguese). Each processing
only says which stages it has (STAGES) and how its final rows are called."""
import pandas as pd

from trajectories.config.rules import GROUPS, in_group_order

# Stages every processing has, in the order they happen (core/build/rows.py).
ROW_STAGES = [
    ("dup_linhas_identicas", "Linhas idênticas", "a mesma linha repetida na view"),
    ("descartado_paciente_invalido", "Sem paciente", "id_pessoa_cliente -1 ou vazio"),
    ("descartado_data_sentinela", "Data de preenchimento", "1900-01-01 ou 9999-12-31"),
    ("descartado_data_invalida", "Data inválida", "dat_atendimento ilegível"),
    ("descartado_fora_periodo", "Fora do período", "atendimento fora de início–fim"),
]

# Counters per dimension: suffix -> description.
DIMENSION_COUNTERS = [
    ("linhas_lidas", "linhas lidas"),
    ("chave_invalida", "linhas sem id_pessoa válido (descartadas)"),
    ("linhas_colapsadas", "linhas colapsadas em 1 por paciente"),
    ("titularidade_ambigua", "pacientes TITULAR e DEPENDENTE ao mesmo tempo"),
    ("linhas_sem_comorbidade", "linhas sem comorbidade (programas de cuidado; não contam)"),
    ("linhas_cancer", "linhas com CID de neoplasia (qualquer tipo)"),
    ("pacientes_cancer", "pacientes com CID de pulmão, próstata ou colorretal"),
    ("requisitante_ausente", "view requisitante sem CID (não encontrada)"),
    ("executante_ausente", "view executante sem CID (não encontrada)"),
    ("ausente", "view não encontrada"),
    ("vazia", "view vazia"),
]
DIMENSIONS = ("pessoa", "endereco", "drg", "cid", "comorbidades")


class CleaningSummary:
    STAGES = ROW_STAGES           # (counter, stage, reason) in order
    VIEW = "requisitante"         # view the rows come from
    FINAL_LABEL = "Linhas finais" # last bar of the funnel
    ITEMS_KEY = "n_eventos"       # manifest key with the number of final rows
    GENERATED = ()                # counters of the final rows (not shown as "others")

    def __init__(self, quality, manifest):
        self.c = quality.get("contagens", {})
        self.removed_columns = quality.get("colunas_removidas", {})
        self.manifest = manifest
        self._used = {"linhas_lidas", *self.GENERATED}

    def funnel(self):
        """One row per stage: removed, remaining and % of the rows read."""
        read = int(self.c.get("linhas_lidas", 0))
        rows, left = [("Linhas lidas", f"view {self.VIEW}, todas as competências", 0, read)], read
        for key, stage, reason in self.STAGES:
            n = int(self.c.get(key, 0))
            self._used.add(key)
            left -= n
            rows.append((stage, reason, n, left))
        df = pd.DataFrame(rows, columns=["etapa", "motivo", "removidas", "restantes"])
        df["% removidas"] = (100 * df["removidas"] / max(1, read)).round(1)
        return df

    def funnel_figure(self):
        """Waterfall: rows read -> each cut -> final rows."""
        import plotly.graph_objects as go
        f = self.funnel()
        f = f[(f.index == 0) | (f["removidas"] > 0)]                 # stages without cuts disappear
        x = f["etapa"].tolist() + [self.FINAL_LABEL]
        y = [f["restantes"].iloc[0]] + (-f["removidas"].iloc[1:]).tolist() + [f["restantes"].iloc[-1]]
        fig = go.Figure(go.Waterfall(
            x=x, y=y, measure=["absolute"] + ["relative"] * (len(x) - 2) + ["total"],
            text=[f"{abs(v):,}" for v in y], textposition="outside",
            decreasing=dict(marker=dict(color="#d9534f")), totals=dict(marker=dict(color="#2e7d32")),
            increasing=dict(marker=dict(color="#607d8b")), connector=dict(line=dict(color="#999"))))
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10), showlegend=False,
                          yaxis_title="linhas")
        return fig

    @property
    def final_rows(self):
        return int(self.manifest.get(self.ITEMS_KEY, self.funnel()["restantes"].iloc[-1]))

    def dimensions(self):
        """Rows = counters, columns = views; plus patients without the view and rows kept."""
        data = {}
        for v in DIMENSIONS:
            col = {}
            for suffix, desc in DIMENSION_COUNTERS:
                key = f"{v}_{suffix}"
                if key in self.c:
                    col[desc] = int(self.c[key])
                    self._used.add(key)
            kept = [(f"detalhe_{v}_linhas", "linhas guardadas na ficha do paciente")]
            if v == "comorbidades":
                kept.append(("detalhe_programas_linhas", "programas de cuidado guardados na ficha"))
            for key, desc in (*kept,
                              (f"pacientes_sem_{v}", "pacientes da base sem registro nesta view")):
                if key in self.c:
                    col[desc] = int(self.c[key])
                    self._used.add(key)
            data[v] = col
        df = pd.DataFrame(data)
        order = [d for _, d in DIMENSION_COUNTERS] + ["linhas guardadas na ficha do paciente",
                                                      "programas de cuidado guardados na ficha",
                                                      "pacientes da base sem registro nesta view"]
        return df.reindex([o for o in order if o in df.index]).astype("Int64")

    def groups(self):
        """Patients per group, cancer first and controle last."""
        g = pd.Series(self.manifest.get("grupos", {}), dtype="int64")
        self._used.update(f"grupo_{k}" for k in g.index)
        names = in_group_order(list(GROUPS))
        df = pd.DataFrame({"grupo": names, "pacientes": [int(g.get(k, 0)) for k in names],
                           "critério": [GROUPS[k] for k in names]})
        df["%"] = (100 * df["pacientes"] / max(1, df["pacientes"].sum())).round(1)
        return df

    def others(self):
        """Counters that no table above shows (e.g. created later)."""
        self.funnel(), self.dimensions(), self.groups()
        rest = {k: v for k, v in self.c.items() if k not in self._used}
        return pd.Series(rest, name="n", dtype="int64").sort_index()
