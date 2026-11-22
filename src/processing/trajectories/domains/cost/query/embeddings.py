"""Consulta dos mapas de embeddings dos procedimentos (gravados por `main.py cost embeddings`, um por modelo
x agrupamento): o gráfico 2D (cor = categoria ou grupo, tamanho = custo), os que destoam, o resumo de cada
grupo e a comparação entre os mapas. Só lê."""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from trajectories.config.storage import NO_TOPIC_CLUSTER
from trajectories.core.formatting import PLOTLY_SEPARATORS

COLOR_BY = {"Categoria (regras dos rótulos)": "categoria", "Grupo (embeddings)": "cluster_nome"}
# tudo só dos pacientes com câncer (o mapa é gerado só com os itens deles)
SIZE_BY = {"Preço unitário": "preco_unitario", "Custo total": "custo_total", "Nº de itens": "n_itens",
           "Nº de pacientes": "n_pacientes"}
NO_CATEGORY = "(sem categoria)"
OUTLIER_COLOR = "#ff2d2d"
# cores só deste mapa: claras e bem separadas, visíveis no fundo escuro e no claro (nenhuma preta)
MAP_CATEGORY_COLORS = {
    "consultas ambulatoriais": "#4c9be8", "exames laboratoriais": "#2cc990", "exames de imagem": "#f2c14e",
    "procedimentos oncologicos": "#d63af9", "internacao": "#b5e550", "cirurgias": "#f28c38",
    "outros exames": "#5dd6e0", "servicos complementares": "#a8a8a8", NO_CATEGORY: "#7a7a7a",
}
CLUSTER_COLORS = px.colors.qualitative.Light24 + px.colors.qualitative.Pastel
NO_TOPIC_COLOR = "#5f5f5f"       # grupo 0 do bertopic: os códigos que não se encaixam em nenhum grupo
# o gráfico abre na nuvem principal: os 1% de pontos mais afastados em cada eixo ficam fora da tela (o
# botão "Autoscale" do gráfico mostra todos)
ZOOM_QUANTILES = (0.01, 0.99)
HOVER = {"cod_prod_med": True, "procedimento": True, "tipo": True, "rotulo": True, "categoria": True,
         "cluster_nome": True, "preco_unitario": ":,.2f", "custo_total": ":,.2f", "n_itens": ":,", "n_pacientes": ":,",
         "z_preco_cluster": ":.1f", "x": False, "y": False}
LABELS = {"cod_prod_med": "código", "procedimento": "procedimento", "tipo": "tipo", "rotulo": "rótulo",
          "categoria": "categoria", "cluster_nome": "grupo", "preco_unitario": "preço unitário (R$)",
          "custo_total": "custo total (R$)", "n_itens": "itens",
          "n_pacientes": "pacientes", "z_preco_cluster": "z do preço no cluster", "tamanho": "tamanho"}


def procedure_map_figure(df, color_by="categoria", size_by="preco_unitario", mark_outliers=True):
    """Cada ponto é um código de procedimento; perto = descrições parecidas. Área da bolota = `size_by`
    (sem valor = a menor bolota). Os que destoam no preço do cluster ganham um contorno vermelho."""
    d = df.assign(tamanho=df[size_by].fillna(0).clip(lower=0),
                  categoria=df["categoria"].fillna(NO_CATEGORY))
    cluster_order = d.sort_values("cluster")["cluster_nome"].unique().tolist()
    if color_by == "categoria":
        colors = {"color_discrete_map": MAP_CATEGORY_COLORS,
                  "category_orders": {"categoria": list(MAP_CATEGORY_COLORS)}}
    else:
        no_topic = d.loc[d["cluster"] == NO_TOPIC_CLUSTER, "cluster_nome"].unique()
        colors = {"color_discrete_sequence": CLUSTER_COLORS, "category_orders": {"cluster_nome": cluster_order},
                  "color_discrete_map": {n: NO_TOPIC_COLOR for n in no_topic}}
    fig = px.scatter(d, x="x", y="y", color=color_by, size="tamanho", size_max=40, opacity=0.7,
                     hover_data={**HOVER, "tamanho": False}, labels=LABELS, render_mode="webgl", **colors)
    fig.update_traces(marker=dict(sizemin=3, line=dict(width=0)))
    out = d[d["destoa"].fillna(False).astype(bool)]
    if mark_outliers and len(out):
        fig.add_trace(go.Scattergl(
            x=out["x"], y=out["y"], mode="markers", name="preço fora do normal do grupo",
            marker=dict(size=16, color="rgba(0,0,0,0)", line=dict(color=OUTLIER_COLOR, width=2.5)),
            text=out["procedimento"], hovertemplate="%{text}<extra>destoa</extra>"))
    # abre na nuvem principal e ocupa toda a largura (os eixos do t-SNE não têm unidade: esticar não muda nada)
    fig.update_layout(height=850, separators=PLOTLY_SEPARATORS, legend=dict(itemsizing="constant"),
                      margin=dict(l=0, r=0, t=10, b=0),
                      xaxis=dict(visible=False, range=zoom_range(d["x"])),
                      yaxis=dict(visible=False, range=zoom_range(d["y"])))
    return fig


def zoom_range(values, pad=0.05):
    """Faixa do eixo entre os quantis ZOOM_QUANTILES, com uma folga; None (automático) sem pontos."""
    v = pd.to_numeric(values, errors="coerce").dropna()
    if v.empty:
        return None
    lo, hi = v.quantile(ZOOM_QUANTILES[0]), v.quantile(ZOOM_QUANTILES[1])
    span = (hi - lo) or 1.0
    return [float(lo - pad * span), float(hi + pad * span)]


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
    cols = [c for c in MAP_CATEGORY_COLORS if c in tab.columns]
    return tab.reindex(index=order, columns=cols).fillna(0).astype(int)


def with_value_share(df):
    """% dos códigos com preço (os sem valor, como material e medicamento, ficam na menor bolota)."""
    return float(np.mean(df["preco_unitario"].notna())) if len(df) else 0.0


def for_cancer(df, by_cancer, cancer):
    """O mapa só com os códigos usados no `cancer`, com os itens, os pacientes e o custo total dele (o
    preço unitário, o grupo e a posição não mudam). Sem `by_cancer` (ou com os 3 juntos), o mapa inteiro."""
    if by_cancer is None or cancer is None:
        return df
    numbers = by_cancer[by_cancer["cancer"] == cancer].drop(columns="cancer")
    keep = df.drop(columns=[c for c in numbers.columns if c != "cod_prod_med"])
    return keep.merge(numbers, on="cod_prod_med", how="inner")[df.columns]


def purity(df):
    """Concordância com as regras dos rótulos: a parte dos códigos (fora do grupo 0) cuja categoria é a mais
    comum do seu grupo. Sobe sozinha com mais grupos (grupos pequenos são mais puros)."""
    d = df[df["cluster"] != NO_TOPIC_CLUSTER].assign(categoria=lambda x: x["categoria"].fillna(NO_CATEGORY))
    if d.empty:
        return np.nan
    return float(d.groupby(["cluster", "categoria"]).size().groupby(level=0).max().sum() / len(d))


def compare_runs(runs):
    """1 linha por mapa ({pasta: (mapa, manifesto)}): modelo, agrupamento, quantos grupos, quantos sem
    tópico, a concordância com as categorias e quantos destoam."""
    rows = []
    for name, (df, info) in runs.items():
        rows.append({"mapa": name, "modelo": info.get("modelo"), "agrupamento": info.get("agrupamento"),
                     "n_grupos": int(df.loc[df["cluster"] != NO_TOPIC_CLUSTER, "cluster"].nunique()),
                     "pct_sem_topico": 100 * float((df["cluster"] == NO_TOPIC_CLUSTER).mean()),
                     "pct_concordancia_categoria": 100 * purity(df),
                     "n_destoam": int(df["destoa"].fillna(False).astype(bool).sum()),
                     "gerado_em": info.get("gerado_em")})
    return pd.DataFrame(rows)
