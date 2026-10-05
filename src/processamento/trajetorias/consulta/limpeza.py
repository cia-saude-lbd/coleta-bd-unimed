"""Resumo da limpeza: lê qualidade.json + manifesto.json e organiza em tabelas."""
import pandas as pd

# Etapas na ordem em que acontecem (construcao/eventos.py); cada uma remove linhas.
ETAPAS_EVENTOS = [
    ("dup_linhas_identicas", "Linhas idênticas", "a mesma linha repetida na view"),
    ("descartado_paciente_invalido", "Sem paciente", "id_pessoa_cliente -1 ou vazio"),
    ("descartado_data_sentinela", "Data de preenchimento", "1900-01-01 ou 9999-12-31"),
    ("descartado_data_invalida", "Data inválida", "dat_atendimento ilegível"),
    ("descartado_fora_periodo", "Fora do período", "atendimento fora de início–fim"),
    ("descartado_item_nao_clinico", "Item não clínico",
     "material, medicamento, taxa ou diária que não é oncológico"),
    ("dup_eventos_colapsados", "Evento repetido",
     "mesmo paciente, data, id_solic e procedimento em várias linhas (fica 1, com n_linhas)"),
    ("dup_entre_competencias", "Refaturamento", "mesmo evento em mais de uma competência (fica a 1ª)"),
]

# Contadores por dimensão: sufixo -> descrição.
CONTADORES_DIMENSAO = [
    ("linhas_lidas", "linhas lidas"),
    ("chave_invalida", "linhas sem id_pessoa válido (descartadas)"),
    ("linhas_colapsadas", "linhas colapsadas em 1 por paciente"),
    ("titularidade_ambigua", "pacientes TITULAR e DEPENDENTE ao mesmo tempo"),
    ("linhas_sem_comorbidade", "linhas sem comorbidade (programas de cuidado; não contam)"),
    ("ausente", "view não encontrada"),
    ("vazia", "view vazia"),
]
DIMENSOES = ("pessoa", "endereco", "drg", "comorbidades")

GRUPOS = {
    "cancer": "DRG de câncer + evento oncológico (tem data de sentinela)",
    "cancer_sem_data": "DRG de câncer, sem evento oncológico no período",
    "onco_sem_drg": "evento oncológico, sem DRG de câncer",
    "controle": "nem DRG de câncer nem evento oncológico",
}


class ResumoLimpeza:
    def __init__(self, qualidade, manifesto):
        self.c = qualidade.get("contagens", {})
        self.colunas_removidas = qualidade.get("colunas_removidas", {})
        self.man = manifesto
        self._usados = {"linhas_lidas", "eventos_gerados"}

    def funil(self):
        """Uma linha por etapa: removidas, restantes e % das linhas lidas."""
        lidas = int(self.c.get("linhas_lidas", 0))
        linhas, resta = [("Linhas lidas", "view requisitante, todas as competências", 0, lidas)], lidas
        for chave, etapa, motivo in ETAPAS_EVENTOS:
            n = int(self.c.get(chave, 0))
            self._usados.add(chave)
            resta -= n
            linhas.append((etapa, motivo, n, resta))
        df = pd.DataFrame(linhas, columns=["etapa", "motivo", "removidas", "restantes"])
        df["% removidas"] = (100 * df["removidas"] / max(1, lidas)).round(1)
        return df

    def figura_funil(self):
        """Cascata: linhas lidas -> cada corte -> eventos finais."""
        import plotly.graph_objects as go
        f = self.funil()
        f = f[(f.index == 0) | (f["removidas"] > 0)]                 # etapas sem corte somem
        x = f["etapa"].tolist() + ["Eventos finais"]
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
    def eventos_finais(self):
        return int(self.man.get("n_eventos", self.funil()["restantes"].iloc[-1]))

    def dimensoes(self):
        """Linhas = contadores, colunas = views; mais pacientes sem a view e linhas guardadas."""
        dados = {}
        for v in DIMENSOES:
            col = {}
            for suf, desc in CONTADORES_DIMENSAO:
                chave = f"{v}_{suf}"
                if chave in self.c:
                    col[desc] = int(self.c[chave])
                    self._usados.add(chave)
            guardadas = [(f"detalhe_{v}_linhas", "linhas guardadas na ficha do paciente")]
            if v == "comorbidades":
                guardadas.append(("detalhe_programas_linhas", "programas de cuidado guardados na ficha"))
            for chave, desc in (*guardadas,
                                (f"pacientes_sem_{v}", "pacientes da base sem registro nesta view")):
                if chave in self.c:
                    col[desc] = int(self.c[chave])
                    self._usados.add(chave)
            dados[v] = col
        df = pd.DataFrame(dados)
        ordem = [d for _, d in CONTADORES_DIMENSAO] + ["linhas guardadas na ficha do paciente",
                                                       "programas de cuidado guardados na ficha",
                                                       "pacientes da base sem registro nesta view"]
        return df.reindex([o for o in ordem if o in df.index]).astype("Int64")

    def grupos(self):
        g = pd.Series(self.man.get("grupos", {}), dtype="int64")
        self._usados.update(f"grupo_{k}" for k in g.index)
        df = pd.DataFrame({"grupo": list(GRUPOS), "pacientes": [int(g.get(k, 0)) for k in GRUPOS],
                           "critério": list(GRUPOS.values())})
        df["%"] = (100 * df["pacientes"] / max(1, df["pacientes"].sum())).round(1)
        return df

    def outros(self):
        """Contadores que nenhuma tabela acima mostra (ex.: criados depois)."""
        self.funil(), self.dimensoes(), self.grupos()
        resto = {k: v for k, v in self.c.items() if k not in self._usados}
        return pd.Series(resto, name="n", dtype="int64").sort_index()
