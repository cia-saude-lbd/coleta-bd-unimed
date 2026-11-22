"""Aba "Procedimentos (embeddings · teste)" do app de custo: o mapa 2D dos códigos de procedimento a partir
da descrição (sugestão do orientador). Cor = categoria ou grupo, tamanho da bolota = custo. Só lê
embeddings/ do processamento de custo (gerado por `main.py cost embeddings`: um mapa por modelo x
agrupamento, escolhido na aba). Textos em português."""
import streamlit as st

from trajectories.config.storage import NO_TOPIC_CLUSTER
from trajectories.core.formatting import thousands
from trajectories.domains.cost.query.embeddings import (COLOR_BY, MAP_CATEGORY_COLORS, NO_CATEGORY, SIZE_BY,
                                                        category_by_cluster, cluster_summary, compare_runs,
                                                        for_cancer, outliers, procedure_map_figure,
                                                        with_value_share)
from trajectories.domains.cost.query.repository import CostRepository

GUIDE = """
**O que é.** Cada ponto é um **código de procedimento**. A descrição dele (ex.: "HEMOGRAMA COM CONTAGEM DE
PLAQUETAS") vira um vetor numérico (o *embedding*), de modo que descrições parecidas ficam com vetores
parecidos. Os vetores são agrupados e projetados em 2D só para o gráfico.

**Só pacientes com câncer.** Entram só os códigos usados nos pacientes com câncer, e o preço, o custo, os
itens e os pacientes de cada código vêm só dos itens deles. Em **Câncer**, escolha os 3 juntos ou um só
(pulmão, próstata ou colorretal): o mapa fica só com os códigos usados naquele câncer, e o custo total, os
itens e os pacientes passam a ser só dele. Os grupos e a posição dos pontos não mudam (foram feitos com os
3 juntos: a descrição de um código é a mesma em qualquer câncer), nem o preço unitário (é preço de tabela).

**Os mapas.** Cada mapa é um **modelo de embedding** × um **agrupamento** (escolha em *Modelo de
embedding* e *Agrupamento*: aparecem só os que foram rodados):
- modelos: `minilm`, `mpnet`, `e5`, `bge-m3` (redes multilíngues do sentence-transformers, nenhuma médica)
  ou `tfidf` (pedaços de 3 a 5 letras da descrição, sem rede);
- `kmeans`: o número de grupos é escolhido antes (30) e todo código cai num grupo. O nome do grupo é a
  descrição do código mais perto do centro (um exemplo do grupo). Mapa 2D por t-SNE;
- `bertopic`: **acha os grupos sozinho** (UMAP + HDBSCAN: o número sai dos dados). Quem não se encaixa em
  nenhum grupo fica no **grupo 0, "sem tópico"** (cinza). O nome do grupo são as **palavras típicas** dele
  (c-TF-IDF). Mapa 2D por UMAP.

**Como ler o gráfico.**
- **Perto = descrição parecida.** A posição não tem unidade: os eixos não significam nada sozinhos.
- **Cor:** a **categoria** que as regras dos rótulos dão ao código, ou o **grupo** que saiu do texto.
  Pintando pela categoria, um grupo de pontos de uma cor só mostra que o texto concorda com as regras; uma
  cor no meio de outra mostra um código que as regras talvez classifiquem mal.
- **Tamanho da bolota:**
  - **preço unitário** = quanto custa fazer o procedimento **uma vez** (o preço de tabela);
  - **custo total** = quanto **se gastou no total** com o código = preço unitário × quantas vezes foi
    feito. Ex.: hemograma a R$ 10 feito 50.000 vezes = R$ 500.000; cirurgia a R$ 20.000 feita 5 vezes =
    R$ 100.000. No preço unitário a cirurgia é a bolota grande; no custo total, o hemograma;
  - nº de itens (quantas vezes foi feito) ou nº de pacientes.

  **O mapa abre só com os códigos com preço** (o objetivo é ver os preços). A maioria dos materiais e
  medicamentos vem sem valor: desmarque *Só códigos com preço* para vê-los (sem valor = a menor bolota).
- **Zoom:** o gráfico abre na nuvem principal; o botão *Autoscale* (canto de cima) mostra todos os pontos.
  Arraste para aproximar; duplo clique volta.
- **Anel vermelho = preço fora do normal do grupo.** O gráfico desenha um anel vermelho em volta da
  bolota de um código quando o **preço unitário dele é muito maior que o dos outros códigos do mesmo
  grupo**. Como é feito:
  1. em cada grupo, pego o preço unitário dos códigos que têm preço e acho o **preço típico** do grupo (a
     mediana: metade custa menos, metade mais);
  2. vejo o quanto os preços do grupo costumam se afastar do típico, contando em "vezes" (R$ 20 está a 2
     vezes de R$ 10, assim como R$ 2.000 está a 2 vezes de R$ 1.000);
  3. o código ganha o anel quando está **bem mais longe, para cima**, do que os códigos do grupo
     costumam ficar (mais de 3 vezes o afastamento normal).

  Exemplo: num grupo de fios de sutura que custam de R$ 8 a R$ 15, um fio de R$ 400 ganha o anel; um de
  R$ 18, não. Só vale em grupos com pelo menos 5 códigos com preço (com menos, não dá para dizer o que é
  normal), nunca no grupo 0 (sem tópico), e só para cima. A tabela *Os que destoam no preço do grupo* lista
  cada um, com quantas vezes o preço típico do grupo ele custa. São candidatos a exceção: um preço errado,
  ou um procedimento que o texto juntou com outros mas é de fato diferente (ex.: a mesma cirurgia por vídeo
  ou aberta).

  *Detalhe técnico:* z robusto do log10 do preço no grupo, (log − mediana) / (1,4826 × MAD) > 3, com MAD
  mínimo de 0,1.

**Cuidados.** É um teste: o resultado muda com o modelo, o agrupamento e a semente. O texto não sabe o
preço: dois procedimentos com nomes parecidos podem ter custos bem diferentes de verdade (ex.: a mesma
cirurgia por vídeo ou aberta).
"""


CANCER_LABELS = {"3 cânceres": "Os 3 cânceres", "pulmao": "Pulmão", "prostata": "Próstata",
                 "colorretal": "Colorretal"}


@st.cache_data
def _load(folder, run, version):
    return CostRepository(folder).procedure_embeddings(run)


@st.cache_data
def _load_by_cancer(folder, run, version):
    return CostRepository(folder).procedure_embeddings_by_cancer(run)


def _clustering_label(info):
    groups = f"{info.get('n_clusters', '?')} grupos"
    if info.get("agrupamento") == "bertopic":
        groups += f", {thousands(info.get('n_sem_topico', 0))} sem tópico"
    return f"{info.get('agrupamento', '?')} ({groups})"


def _compare(folder, runs):
    with st.expander(f"Comparar os {len(runs)} mapas gerados"):
        st.caption("`concordância com a categoria` = a parte dos códigos (fora do grupo 0) cuja categoria é a "
                   "mais comum do seu grupo: alta = o texto separa como as regras dos rótulos. Ela sobe sozinha "
                   "com mais grupos; compare mapas com número de grupos parecido.")
        loaded = {run: _load(folder, run, version) for run, version in runs.items()}
        st.dataframe(compare_runs(loaded), hide_index=True, width="stretch", column_config={
            "pct_sem_topico": st.column_config.NumberColumn("% sem tópico", format="%.0f%%"),
            "pct_concordancia_categoria": st.column_config.NumberColumn("concordância com a categoria",
                                                                        format="%.0f%%")})


def _choose_run(found):
    """Modelo e agrupamento, cada um só com o que foi rodado (`found` = {pasta: manifesto}, o mais novo
    primeiro). Devolve a pasta escolhida."""
    top = st.columns([1, 1, 1])
    full = {}
    for run, info in found.items():
        full.setdefault(info.get("modelo", run), str(info.get("modelo_completo", "")).split("/")[-1])
    model = top[0].selectbox("Modelo de embedding", list(full), key="emb::modelo",
                             format_func=lambda m: f"{m} ({full[m]})" if full[m] and full[m] != m else m,
                             help="Só os modelos já rodados (`main.py cost embeddings --model ...`).")
    options = {run: info for run, info in found.items() if info.get("modelo", run) == model}
    run = top[1].selectbox("Agrupamento", list(options), key="emb::agrupamento",
                           format_func=lambda r: _clustering_label(options[r]),
                           help="Só os agrupamentos já rodados com este modelo (`--clustering ...`).")
    return run, top[2]


def _render(folder, runs, found):
    run, cancer_col = _choose_run(found)
    df, info = _load(folder, run, runs[run])
    by_cancer = _load_by_cancer(folder, run, runs[run])
    cancers = [c for c in CANCER_LABELS if by_cancer is not None and c in set(by_cancer["cancer"])]
    cancer = cancer_col.selectbox("Câncer", cancers or ["3 cânceres"], format_func=lambda c: CANCER_LABELS.get(c, c),
                              key="emb::cancer", disabled=not cancers,
                              help="Os grupos e a posição dos pontos são os mesmos; mudam os códigos que "
                                   "aparecem e o custo total, os itens e os pacientes de cada um.")
    df = for_cancer(df, by_cancer, cancer if cancers else None)
    if len(runs) > 1:
        _compare(folder, runs)
    with st.expander("O que é e como ler o mapa dos procedimentos", expanded=False):
        st.markdown(GUIDE)
    c = st.columns(4)
    c[0].metric(f"Códigos ({CANCER_LABELS.get(cancer, cancer).lower()})", thousands(len(df)))
    c[1].metric("Grupos", info["n_clusters"],
                help="No bertopic, sem contar o grupo 0 (sem tópico).")
    c[2].metric("Preço fora do normal do grupo", thousands(int(df["destoa"].sum())),
                help="Os códigos com anel vermelho (veja 'O que é e como ler').")
    c[3].metric("Com preço", f"{100 * with_value_share(df):.0f}%")
    no_topic = int((df["cluster"] == NO_TOPIC_CLUSTER).sum())
    st.caption(f"Modelo {info.get('modelo_completo', info.get('modelo'))} · agrupamento {info.get('agrupamento')} "
               f"· {thousands(no_topic)} códigos sem tópico · gerado em {info['gerado_em']} · semente "
               f"{info['semente']}" if info.get("agrupamento") == "bertopic" else
               f"Modelo {info.get('modelo_completo', info.get('modelo'))} · agrupamento {info.get('agrupamento')} "
               f"· gerado em {info['gerado_em']} · semente {info['semente']}")

    c1, c2, c3 = st.columns([1, 1, 2])
    color = c1.radio("Cor", list(COLOR_BY), key="emb::cor")
    size = c2.radio("Tamanho da bolota", list(SIZE_BY), key="emb::tamanho")
    category = df["categoria"].fillna(NO_CATEGORY)
    cats = [c for c in MAP_CATEGORY_COLORS if c in set(category)]
    chosen = c3.multiselect("Categorias", cats, default=cats, key="emb::categorias")
    only_priced = c3.checkbox("Só códigos com preço", value=True, key="emb::com_preco",
                              help="O objetivo do mapa é ver os códigos com preço; desmarque para ver todos "
                                   "(sem preço = a menor bolota).")
    hide_no_topic = c3.checkbox("Esconder os sem tópico (grupo 0)", value=False, key="emb::sem_topico",
                                disabled=not no_topic)
    view = df[category.isin(chosen)]
    if only_priced:
        view = view[view["preco_unitario"].notna()]
    if hide_no_topic:
        view = view[view["cluster"] != NO_TOPIC_CLUSTER]
    if view.empty:
        st.info("Nenhum código com esse filtro.")
        return
    st.plotly_chart(procedure_map_figure(view, COLOR_BY[color], SIZE_BY[size]), width="stretch",
                    key="emb::mapa")

    st.subheader("Os que destoam no preço do grupo")
    st.caption("Os códigos com anel vermelho: o preço unitário é muito maior que o preço típico (a mediana) "
               "dos códigos do mesmo grupo. `× o preço do grupo` = quantas vezes o preço típico ele custa; "
               "`z` = quantas vezes mais longe do típico do que o grupo costuma ficar (acima de 3 = anel).")
    st.dataframe(outliers(view), hide_index=True, width="stretch", column_config={
        "preco_unitario": st.column_config.NumberColumn("preço unitário", format="R$ %.2f"),
        "razao_preco_cluster": st.column_config.NumberColumn("× o preço do grupo", format="%.1f"),
        "z_preco_cluster": st.column_config.NumberColumn("z", format="%.1f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})

    st.subheader("Grupos × categorias")
    st.caption("Um grupo com quase tudo numa categoria (pct alto) = o texto e as regras dos rótulos "
               "concordam. Grupos misturados mostram onde as categorias e o texto se separam.")
    st.dataframe(cluster_summary(view), hide_index=True, width="stretch", column_config={
        "pct_categoria_principal": st.column_config.NumberColumn("% na categoria principal", format="%.0f%%"),
        "preco_mediano": st.column_config.NumberColumn("preço mediano", format="R$ %.2f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})
    with st.expander("Quantos códigos de cada categoria há em cada grupo"):
        st.dataframe(category_by_cluster(view), width="stretch")


def render(folder, code_version):
    """A aba inteira; sem nenhum mapa gerado, diz como gerar."""
    repo = CostRepository(folder)
    found = repo.embedding_runs()
    if not found:
        msg = ("Ainda não há mapa dos procedimentos neste processamento. Gere com "
               "`poetry install --with embeddings` e depois `python main.py cost embeddings` "
               "(ex.: `--model minilm e5 --clustering kmeans bertopic`; `--model tfidf` não baixa modelo).")
        if (repo.layout.embeddings_dir / "procedimentos.parquet").exists():
            msg += (" O mapa que existe é da versão antiga (todos os pacientes, uma pasta só) e não é mais "
                    "lido: gere de novo.")
        st.info(msg)
        return
    runs = {run: (repo.layout.procedure_embeddings(run).stat().st_mtime, code_version) for run in found}
    st.fragment(_render)(str(folder), runs, found)
