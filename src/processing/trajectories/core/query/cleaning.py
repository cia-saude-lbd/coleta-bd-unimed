"""Resumo da limpeza, igual nos dois processamentos: lê qualidade.json + manifesto.json e organiza
em tabelas (nomes de coluna e descrições são o que os apps mostram, em português). Cada processamento
só diz quais etapas tem (STAGES) e como se chamam suas linhas finais."""
import pandas as pd

from trajectories.config.rules import GROUPS, in_group_order
from trajectories.core.formatting import PLOTLY_SEPARATORS, thousands

# Etapas que todo processamento tem, na ordem em que acontecem (core/build/rows.py).
ROW_STAGES = [
    ("dup_linhas_identicas", "Linhas idênticas", "a mesma linha repetida na view"),
    ("descartado_paciente_invalido", "Sem paciente", "id_pessoa_cliente -1 ou vazio"),
    ("descartado_data_sentinela", "Data de preenchimento", "1900-01-01 ou 9999-12-31"),
    ("descartado_data_invalida", "Data inválida", "dat_atendimento ilegível"),
    ("descartado_fora_periodo", "Fora do período", "atendimento fora de início–fim"),
]

# Contadores por dimensão: sufixo -> descrição.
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
DIMENSIONS = ("pessoa", "drg", "cid", "comorbidades")


class CleaningSummary:
    STAGES = ROW_STAGES           # (contador, etapa, motivo) em ordem
    VIEW = "requisitante"         # view de onde vêm as linhas
    FINAL_LABEL = "Linhas finais" # última barra do funil
    ITEMS_KEY = "n_eventos"       # chave do manifesto com o número de linhas finais
    GENERATED = ()                # contadores das linhas finais (não aparecem em "outros")

    def __init__(self, quality, manifest):
        self.c = quality.get("contagens", {})
        self.removed_columns = quality.get("colunas_removidas", {})
        self.manifest = manifest
        self._used = {"linhas_lidas", *self.GENERATED}

    def funnel(self):
        """Uma linha por etapa: removidas, restantes e % das linhas lidas."""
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
        """Cascata: linhas lidas -> cada corte -> linhas finais."""
        import plotly.graph_objects as go
        f = self.funnel()
        f = f[(f.index == 0) | (f["removidas"] > 0)]                 # etapas sem corte somem
        x = f["etapa"].tolist() + [self.FINAL_LABEL]
        y = [f["restantes"].iloc[0]] + (-f["removidas"].iloc[1:]).tolist() + [f["restantes"].iloc[-1]]
        fig = go.Figure(go.Waterfall(
            x=x, y=y, measure=["absolute"] + ["relative"] * (len(x) - 2) + ["total"],
            text=[thousands(abs(v)) for v in y], textposition="outside",
            decreasing=dict(marker=dict(color="#d9534f")), totals=dict(marker=dict(color="#2e7d32")),
            increasing=dict(marker=dict(color="#607d8b")), connector=dict(line=dict(color="#999"))))
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10), showlegend=False,
                          separators=PLOTLY_SEPARATORS,
                          yaxis_title="linhas")
        return fig

    @property
    def final_rows(self):
        return int(self.manifest.get(self.ITEMS_KEY, self.funnel()["restantes"].iloc[-1]))

    def dimensions(self):
        """Linhas = contadores, colunas = views; mais pacientes sem a view e linhas guardadas."""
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
        """Pacientes por grupo, cancer_com_sentinela primeiro e sem_sinal_cancer por último."""
        g = pd.Series(self.manifest.get("grupos", {}), dtype="int64")
        self._used.update(f"grupo_{k}" for k in g.index)
        names = in_group_order(list(GROUPS))
        df = pd.DataFrame({"grupo": names, "pacientes": [int(g.get(k, 0)) for k in names],
                           "critério": [GROUPS[k] for k in names]})
        df["%"] = (100 * df["pacientes"] / max(1, df["pacientes"].sum())).round(1)
        return df

    def others(self):
        """Contadores que nenhuma tabela acima mostra (ex.: criados depois)."""
        self.funnel(), self.dimensions(), self.groups()
        rest = {k: v for k, v in self.c.items() if k not in self._used}
        return pd.Series(rest, name="n", dtype="int64").sort_index()
