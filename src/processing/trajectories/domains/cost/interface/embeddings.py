"""Aba "Procedimentos (embeddings · teste)" do app de custo: o mapa 2D dos códigos de procedimento a partir
da descrição (sugestão do orientador). Cor = categoria ou cluster, tamanho da bolota = custo. Só lê
embeddings/ do processamento de custo (gerado por `main.py cost embeddings`). Textos em português."""
import streamlit as st

from trajectories.core.formatting import thousands
from trajectories.domains.cost.query.embeddings import (COLOR_BY, MAP_CATEGORY_COLORS, NO_CATEGORY, SIZE_BY,
                                                        category_by_cluster, cluster_summary, outliers,
                                                        procedure_map_figure, with_value_share)
from trajectories.domains.cost.query.repository import CostRepository

GUIDE = """
**O que é.** Cada ponto é um **código de procedimento**. A descrição dele (ex.: "HEMOGRAMA COM CONTAGEM DE
PLAQUETAS") vira um vetor numérico (o *embedding*), de modo que descrições parecidas ficam com vetores
parecidos. Os vetores são agrupados em **clusters** (KMeans) e projetados em 2D (t-SNE) só para o gráfico.

**Só pacientes com câncer.** Entram só os códigos usados nos pacientes com câncer (pulmão, próstata ou
colorretal), e o preço, o custo, os itens e os pacientes de cada código vêm só dos itens deles.

**Como ler o gráfico.**
- **Perto = descrição parecida.** A posição não tem unidade: os eixos não significam nada sozinhos.
- **Cor:** a **categoria** que as regras dos rótulos dão ao código, ou o **cluster** que saiu do texto.
  Pintando pela categoria, um grupo de pontos de uma cor só mostra que o texto concorda com as regras; uma
  cor no meio de outra mostra um código que as regras talvez classifiquem mal.
- **Tamanho da bolota:** o **preço unitário** (quanto custa 1 item do código, o valor de tabela), o **custo
  total** (preço × quantas vezes o código foi usado: o peso no gasto), o nº de itens ou o nº de pacientes.
  Um exame barato e muito pedido é pequeno no preço e grande no custo total. Sem valor (a maioria dos
  materiais e medicamentos vem sem valor) = a menor bolota.
- **Zoom:** o gráfico abre na nuvem principal; o botão *Autoscale* (canto de cima) mostra todos os pontos.
  Arraste para aproximar; duplo clique volta.
- **Contorno vermelho = destoa:** o preço unitário do código está muito acima do preço dos outros códigos
  do mesmo cluster (z robusto do log do preço > 3; só em clusters com pelo menos 5 códigos com preço). São
  as **bolotas grandes no meio de bolotas pequenas**: candidatos a exceção.

**Cuidados.** É um teste: o resultado muda com o modelo de embedding, o número de clusters e a semente. O
texto não sabe o preço: dois procedimentos com nomes parecidos podem ter custos bem diferentes de verdade
(ex.: a mesma cirurgia por vídeo ou aberta).
"""


@st.cache_data
def _load(folder, version):
    return CostRepository(folder).procedure_embeddings()


def _render(folder, version):
    df, info = _load(folder, version)
    if not info.get("so_pacientes_cancer"):
        st.warning("Este mapa foi gerado na versão antiga, com os códigos de **todos** os pacientes. Rode "
                   "`python main.py cost embeddings` de novo para ficar só com os pacientes com câncer.")
    with st.expander("O que é e como ler o mapa dos procedimentos", expanded=False):
        st.markdown(GUIDE)
    c = st.columns(4)
    c[0].metric("Códigos (pacientes com câncer)", thousands(len(df)))
    c[1].metric("Clusters", info["n_clusters"])
    c[2].metric("Destoam no preço do cluster", thousands(int(df["destoa"].sum())))
    c[3].metric("Com preço", f"{100 * with_value_share(df):.0f}%")
    st.caption(f"Gerado em {info['gerado_em']} · método {info['metodo']} ({info['modelo']}) · semente "
               f"{info['semente']}")

    c1, c2, c3 = st.columns([1, 1, 2])
    color = c1.radio("Cor", list(COLOR_BY), key="emb::cor")
    size = c2.radio("Tamanho da bolota", list(SIZE_BY), key="emb::tamanho")
    category = df["categoria"].fillna(NO_CATEGORY)
    cats = [c for c in MAP_CATEGORY_COLORS if c in set(category)]
    chosen = c3.multiselect("Categorias", cats, default=cats, key="emb::categorias")
    only_priced = c3.checkbox("Só códigos com preço", value=False, key="emb::com_preco")
    view = df[category.isin(chosen)]
    if only_priced:
        view = view[view["preco_unitario"].notna()]
    if view.empty:
        st.info("Nenhum código com esse filtro.")
        return
    st.plotly_chart(procedure_map_figure(view, COLOR_BY[color], SIZE_BY[size]), width="stretch",
                    key="emb::mapa")

    st.subheader("Os que destoam no preço do cluster")
    st.caption("Preço unitário muito acima do dos códigos de descrição parecida (mesmo cluster). "
               "`razao_preco_cluster` = preço / preço mediano do cluster.")
    st.dataframe(outliers(view), hide_index=True, width="stretch", column_config={
        "preco_unitario": st.column_config.NumberColumn("preço unitário", format="R$ %.2f"),
        "razao_preco_cluster": st.column_config.NumberColumn("× o preço do cluster", format="%.1f"),
        "z_preco_cluster": st.column_config.NumberColumn("z", format="%.1f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})

    st.subheader("Clusters × categorias")
    st.caption("Um cluster com quase tudo numa categoria (pct alto) = o texto e as regras dos rótulos "
               "concordam. Clusters misturados mostram onde as categorias e o texto se separam.")
    st.dataframe(cluster_summary(view), hide_index=True, width="stretch", column_config={
        "pct_categoria_principal": st.column_config.NumberColumn("% na categoria principal", format="%.0f%%"),
        "preco_mediano": st.column_config.NumberColumn("preço mediano", format="R$ %.2f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})
    with st.expander("Quantos códigos de cada categoria há em cada cluster"):
        st.dataframe(category_by_cluster(view), width="stretch")


def render(folder, code_version):
    """A aba inteira; sem o mapa gerado, diz como gerar."""
    repo = CostRepository(folder)
    if not repo.layout.procedure_embeddings.exists():
        st.info("Ainda não há o mapa dos procedimentos neste processamento. Gere com "
                "`poetry install --with embeddings` e depois `python main.py cost embeddings` "
                "(ou `--method tfidf`, que não baixa modelo).")
        return
    version = (repo.layout.procedure_embeddings.stat().st_mtime, code_version)
    st.fragment(_render)(str(folder), version)
