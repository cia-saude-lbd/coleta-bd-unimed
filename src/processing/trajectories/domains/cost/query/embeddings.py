"""Consulta do mapa de embeddings dos procedimentos (gravado por `main.py cost embeddings`): o gráfico 2D
(cor = categoria ou cluster, tamanho = custo), os que destoam e o resumo de cada cluster. Só lê."""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from trajectories.config.rules import CATEGORY_COLORS
from trajectories.core.formatting import PLOTLY_SEPARATORS

COLOR_BY = {"Categoria (regras dos rótulos)": "categoria", "Cluster (embeddings)": "cluster_nome"}
SIZE_BY = {"Preço unitário": "preco_unitario", "Custo total (todos os pacientes)": "custo_total",
           "Custo total (pacientes com câncer)": "custo_total_cancer", "Nº de itens": "n_itens"}
NO_CATEGORY = "(sem categoria)"
OUTLIER_COLOR = "#d62728"
HOVER = {"cod_prod_med": True, "procedimento": True, "tipo": True, "rotulo": True, "categoria": True,
         "cluster_nome": True, "preco_unitario": ":,.2f", "custo_total": ":,.2f", "n_itens": ":,", "n_pacientes": ":,",
         "z_preco_cluster": ":.1f", "x": False, "y": False}
LABELS = {"cod_prod_med": "código", "procedimento": "procedimento", "tipo": "tipo", "rotulo": "rótulo",
          "categoria": "categoria", "cluster_nome": "cluster", "preco_unitario": "preço unitário (R$)",
          "custo_total": "custo total (R$)", "custo_total_cancer": "custo total, câncer (R$)", "n_itens": "itens",
          "n_pacientes": "pacientes", "z_preco_cluster": "z do preço no cluster", "tamanho": "tamanho"}


def procedure_map_figure(df, color_by="categoria", size_by="preco_unitario", mark_outliers=True):
    """Cada ponto é um código de procedimento; perto = descrições parecidas. Área da bolota = `size_by`
    (sem valor = a menor bolota). Os que destoam no preço do cluster ganham um contorno vermelho."""
    d = df.assign(tamanho=df[size_by].fillna(0).clip(lower=0),
                  categoria=df["categoria"].fillna(NO_CATEGORY))
    cluster_order = d.sort_values("cluster")["cluster_nome"].unique().tolist()
    if color_by == "categoria":
        colors = {"color_discrete_map": {**CATEGORY_COLORS, NO_CATEGORY: "#bbbbbb"},
                  "category_orders": {"categoria": [*CATEGORY_COLORS, NO_CATEGORY]}}
    else:
        colors = {"color_discrete_sequence": px.colors.qualitative.Light24 + px.colors.qualitative.Dark24,
                  "category_orders": {"cluster_nome": cluster_order}}
    fig = px.scatter(d, x="x", y="y", color=color_by, size="tamanho", size_max=45, opacity=0.6,
                     hover_data={**HOVER, "tamanho": False}, labels=LABELS, render_mode="webgl", **colors)
    fig.update_traces(marker=dict(sizemin=3, line=dict(width=0)))
    out = d[d["destoa"].fillna(False).astype(bool)]
    if mark_outliers and len(out):
        fig.add_trace(go.Scattergl(
            x=out["x"], y=out["y"], mode="markers", name="destoa no preço do cluster",
            marker=dict(size=16, color="rgba(0,0,0,0)", line=dict(color=OUTLIER_COLOR, width=2)),
            text=out["procedimento"], hovertemplate="%{text}<extra>destoa</extra>"))
    fig.update_layout(height=700, separators=PLOTLY_SEPARATORS, legend=dict(itemsizing="constant"),
                      xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"))
    return fig


def outliers(df):
    """Os que destoam: preço bem acima do dos outros códigos do mesmo cluster, do mais distante ao menos."""
    cols = ["cod_prod_med", "procedimento", "categoria", "cluster_nome", "preco_unitario", "razao_preco_cluster",
            "z_preco_cluster", "custo_total", "n_itens", "n_pacientes"]
    return df.loc[df["destoa"].fillna(False).astype(bool), cols].sort_values("z_preco_cluster", ascending=False)


def cluster_summary(df):
    """1 linha por cluster: tamanho, a categoria mais comum e quanto do cluster ela é, preço e custo. Um
    cluster quase todo de uma categoria = o texto concorda com as regras dos rótulos."""
    d = df.assign(categoria=df["categoria"].fillna(NO_CATEGORY))
    g = d.groupby("cluster_nome", sort=False)
    top = d.groupby(["cluster_nome", "categoria"]).size().rename("n").reset_index() \
        .sort_values("n", ascending=False).drop_duplicates("cluster_nome").set_index("cluster_nome")
    out = pd.DataFrame({
        "cluster": g["cluster"].first(), "n_codigos": g.size(),
        "categoria_principal": top["categoria"], "pct_categoria_principal": 100 * top["n"] / g.size(),
        "n_categorias": g["categoria"].nunique(), "preco_mediano": g["preco_unitario"].median(),
        "custo_total": g["custo_total"].sum(), "n_destoam": g["destoa"].sum(),
    })
    out["n_destoam"] = out["n_destoam"].astype(int)
    return out.sort_values("cluster").rename_axis("cluster_nome").reset_index()


def category_by_cluster(df):
    """Quantos códigos de cada categoria há em cada cluster (linhas = clusters)."""
    d = df.assign(categoria=df["categoria"].fillna(NO_CATEGORY))
    tab = pd.crosstab(d["cluster_nome"], d["categoria"])
    order = d.sort_values("cluster")["cluster_nome"].unique()
    cols = [c for c in [*CATEGORY_COLORS, NO_CATEGORY] if c in tab.columns]
    return tab.reindex(index=order, columns=cols).fillna(0).astype(int)


def with_value_share(df):
    """% dos códigos com preço (os sem valor, como material e medicamento, ficam na menor bolota)."""
    return float(np.mean(df["preco_unitario"].notna())) if len(df) else 0.0
