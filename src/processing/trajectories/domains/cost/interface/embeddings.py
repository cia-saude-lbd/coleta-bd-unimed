"""Aba "Grupos de procedimentos" do app de custo: o mapa 2D dos códigos de procedimento a partir
da descrição (sugestão do orientador). Dois gráficos com os mesmos pontos: 1) cor = o grupo que o modelo
achou; 2) cor = a categoria das regras dos rótulos. Tamanho da bolota = preço ou custo. Só lê
embeddings/ do processamento de custo (gerado por `main.py cost embeddings`: um mapa por modelo x
agrupamento, escolhido na aba). Textos em português."""
import streamlit as st

from trajectories.config.storage import NO_TOPIC_CLUSTER
from trajectories.core.formatting import thousands
from trajectories.domains.cost.query.embeddings import (NO_CATEGORY, SIZE_BY,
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
O preço unitário é o da **tabela** (sem a inflação); o custo total é o **corrigido pela inflação**.

**Os dois gráficos.** Os mesmos pontos, na mesma posição:
1. **Grupos que o modelo achou** (cor = o grupo que saiu do texto). Em cima dele, escolha o **modelo de
   embedding** e o **agrupamento** (aparecem só os que foram rodados);
2. **Categorias das regras dos rótulos** (cor = a categoria; os 10 grupos de grupos).

Nos dois, clique num item da legenda para escondê-lo ou mostrá-lo; duplo clique deixa só ele.

Um grupo do gráfico 1 que fica com uma cor só no gráfico 2 mostra que o texto concorda com as regras; uma
cor no meio de outra mostra um código que as regras talvez classifiquem mal.

**Modelos e agrupamentos.**
- modelos: `minilm`, `mpnet`, `e5`, `bge-m3` (redes multilíngues do sentence-transformers, nenhuma médica)
  ou `tfidf` (pedaços de 3 a 5 letras da descrição, sem rede);
- `kmeans`: o número de grupos é escolhido antes (30) e todo código cai num grupo. O nome do grupo é a
  descrição do código mais perto do centro (um exemplo do grupo);
- `bertopic`: **acha os grupos sozinho** (UMAP + HDBSCAN: o número sai dos dados). Quem não se encaixa em
  nenhum grupo fica no **grupo 0, "sem tópico"** (cinza). O nome do grupo são as **palavras típicas** dele
  (c-TF-IDF).

**O desenho é o mesmo nos dois agrupamentos.** Com o mesmo modelo, os vetores são os mesmos e a posição
2D também (UMAP dos vetores, calculado uma vez por modelo): trocar KMeans por BERTopic só muda as cores,
os pontos ficam parados. Trocar o **modelo** muda o desenho (outros vetores).

**Como ler o gráfico.**
- **Perto = descrição parecida.** A posição não tem unidade: os eixos não significam nada sozinhos.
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
- **Preço fora do normal do grupo** (a tabela embaixo dos gráficos; não é marcado no gráfico). Um código
  entra na tabela quando o **preço unitário dele é muito maior que o dos outros códigos do mesmo grupo**.
  Como é feito:
  1. em cada grupo, pego o preço unitário dos códigos que têm preço e acho o **preço típico** do grupo (a
     mediana: metade custa menos, metade mais);
  2. vejo o quanto os preços do grupo costumam se afastar do típico, contando em "vezes" (R$ 20 está a 2
     vezes de R$ 10, assim como R$ 2.000 está a 2 vezes de R$ 1.000);
  3. o código entra quando está **bem mais longe, para cima**, do que os códigos do grupo costumam
     ficar (mais de 3 vezes o afastamento normal).

  Exemplo: num grupo de fios de sutura que custam de R$ 8 a R$ 15, um fio de R$ 400 entra; um de
  R$ 18, não. Só vale em grupos com pelo menos 5 códigos com preço (com menos, não dá para dizer o que é
  normal), nunca no grupo 0 (sem tópico), e só para cima. A tabela mostra quantas vezes o preço típico
  do grupo cada um custa. São candidatos a exceção: um preço errado,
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
    """Como o agrupamento funciona, sem contagens: elas dependem dos filtros e ficam nos números embaixo."""
    if info.get("agrupamento") == "bertopic":
        return "bertopic (acha os grupos sozinho)"
    n = (info.get("parametros") or {}).get("n_clusters", info.get("n_clusters", "?"))
    return f"{info.get('agrupamento', '?')} ({n} grupos, número fixo)"


def _compare(folder, runs):
    with st.expander(f"Comparar os {len(runs)} mapas gerados (modelo × agrupamento)"):
        st.caption("`concordância com a categoria` = a parte dos códigos (fora do grupo 0) cuja categoria é a "
                   "mais comum do seu grupo: alta = o texto separa como as regras dos rótulos. Ela sobe sozinha "
                   "com mais grupos; compare mapas com número de grupos parecido.")
        loaded = {run: _load(folder, run, version) for run, version in runs.items()}
        st.dataframe(compare_runs(loaded), hide_index=True, width="stretch", column_config={
            "pct_sem_topico": st.column_config.NumberColumn("% sem tópico", format="%.0f%%"),
            "pct_concordancia_categoria": st.column_config.NumberColumn("concordância com a categoria",
                                                                        format="%.0f%%")})


def _cancer_options(found):
    """Os cânceres com paciente (do mapa mais novo: todos os mapas vêm do mesmo catálogo)."""
    have = next(iter(found.values())).get("n_pacientes_por_cancer") or {}
    return [c for c in CANCER_LABELS if have.get(c)]


def _choose_run(found):
    """Modelo e agrupamento, cada um só com o que foi rodado (`found` = {pasta: manifesto}, o mais novo
    primeiro). Devolve a pasta escolhida e a coluna livre ao lado."""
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


def _priced(df, only_priced):
    return df[df["preco_unitario"].notna()] if only_priced else df


def _render(folder, runs, found):
    with st.expander("O que é e como ler o mapa dos procedimentos", expanded=False):
        st.markdown(GUIDE)

    # o que vale para os dois gráficos
    c = st.columns(3)
    cancers = _cancer_options(found)
    cancer = c[0].selectbox("Câncer", cancers or ["3 cânceres"], format_func=lambda x: CANCER_LABELS.get(x, x),
                            key="emb::cancer", disabled=not cancers,
                            help="Os grupos e a posição dos pontos são os mesmos; mudam os códigos que "
                                 "aparecem e o custo total, os itens e os pacientes de cada um.")
    size = c[1].radio("Tamanho da bolota", list(SIZE_BY), key="emb::tamanho")
    only_priced = c[2].checkbox("Só códigos com preço", value=True, key="emb::com_preco",
                                help="O objetivo do mapa é ver os códigos com preço; desmarque para ver todos "
                                     "(sem preço = a menor bolota).")

    # ---------------------------------------------------------------- 1. grupos do modelo
    st.subheader("1. Grupos que o modelo achou na descrição (embeddings)")
    run, side = _choose_run(found)
    df, info = _load(folder, run, runs[run])
    df = for_cancer(df, _load_by_cancer(folder, run, runs[run]), cancer if cancers else None)
    bertopic = info.get("agrupamento") == "bertopic"
    hide_no_topic = side.checkbox("Esconder os sem tópico (grupo 0)", value=False, key="emb::sem_topico",
                                  help="Os códigos que o BERTopic não pôs em nenhum grupo (cinza).") if bertopic else False
    if len(runs) > 1:
        _compare(folder, runs)
    # os números contam antes de esconder os sem tópico (o mesmo total do kmeans, com os mesmos filtros)
    base = _priced(df, only_priced)
    no_topic = int((base["cluster"] == NO_TOPIC_CLUSTER).sum())
    groups = base[base["cluster"] != NO_TOPIC_CLUSTER] if hide_no_topic else base
    m = st.columns(4)
    in_map = (f"No mapa inteiro (todos os códigos, com e sem preço, os 3 cânceres): "
              f"{thousands(info.get('n_codigos', 0))} códigos, {thousands(info.get('n_clusters', 0))} grupos"
              + (f", {thousands(info.get('n_sem_topico', 0))} sem tópico." if bertopic else "."))
    m[0].metric(f"Códigos ({CANCER_LABELS.get(cancer, cancer).lower()})", thousands(len(base)),
                help="Com os filtros de cima (câncer e preço). É o mesmo número em todos os mapas: muda só o "
                     f"grupo de cada código. {in_map}")
    m[1].metric("Grupos de procedimentos no gráfico", thousands(int(base.loc[base["cluster"] != NO_TOPIC_CLUSTER,
                                                                             "cluster"].nunique())),
                help="Quantos grupos de procedimentos o agrupamento formou (cada grupo = códigos com descrição "
                     "parecida, ex.: fio · sutura · nylon) e aparecem no gráfico, ou seja, que têm algum código "
                     "com os filtros de cima. Muitos grupos só têm códigos sem preço e somem com 'Só códigos com "
                     "preço'. Os sem tópico (grupo 0) não contam. O número na frente de cada grupo na legenda é o "
                     "nome dele (1 = o maior no mapa inteiro), não uma contagem: os números que faltam na legenda "
                     f"são os grupos que sumiram com os filtros. {in_map}")
    if bertopic:
        m[2].metric("Sem tópico (grupo 0)", thousands(no_topic),
                    delta=f"{100 * no_topic / len(base):.0f}% dos códigos" if len(base) else None,
                    delta_color="off",
                    help="Os códigos que o BERTopic não pôs em nenhum grupo (cinza no gráfico), com os filtros "
                         f"de cima. {in_map}" + (" Estão escondidos do gráfico." if hide_no_topic else ""))
    st.caption("Os números contam com os filtros de cima (câncer e só códigos com preço). "
               + in_map)
    m[3].metric("Preço fora do normal do grupo", thousands(int(base["destoa"].sum())),
                help="Preço muito acima do típico do grupo: a lista está na tabela embaixo dos gráficos.")
    if hide_no_topic and no_topic:
        st.caption(f"{thousands(no_topic)} códigos sem tópico escondidos dos dois gráficos e das tabelas abaixo.")
    st.caption(f"Modelo {info.get('modelo_completo', info.get('modelo'))} · agrupamento {info.get('agrupamento')} · "
               f"gerado em {info['gerado_em']} · semente {info['semente']} · "
               f"{100 * with_value_share(df):.0f}% dos códigos deste câncer têm preço")
    if groups.empty:
        st.info("Nenhum código com esse filtro.")
    else:
        st.plotly_chart(procedure_map_figure(groups, "cluster_nome", SIZE_BY[size]), width="stretch",
                        key="emb::mapa_grupos")

    # ---------------------------------------------------------------- 2. categorias das regras
    st.subheader("2. Categorias das regras dos rótulos")
    st.caption("Os mesmos pontos, na mesma posição do gráfico 1 (o mapa do modelo escolhido acima); só muda a "
               "cor, que agora é a categoria das regras dos rótulos. Compare os dois: um grupo do gráfico 1 com "
               "uma cor só aqui = o texto concorda com as regras. Clique numa categoria da legenda para "
               "escondê-la ou mostrá-la; duplo clique deixa só ela.")
    rules = groups                    # os mesmos pontos do gráfico 1 (sem os sem tópico, se escondidos lá)
    m = st.columns(4)
    m[0].metric("Códigos", thousands(len(rules)),
                help="Os mesmos do gráfico 1" + (f", sem os {thousands(no_topic)} sem tópico escondidos lá."
                                                 if hide_no_topic and no_topic else "."))
    m[1].metric("Categorias", len(set(rules["categoria"].fillna(NO_CATEGORY))))
    if rules.empty:
        st.info("Nenhum código com esse filtro.")
    else:
        st.plotly_chart(procedure_map_figure(rules, "categoria", SIZE_BY[size]), width="stretch",
                        key="emb::mapa_categorias")

    # ---------------------------------------------------------------- detalhes dos grupos do modelo
    if groups.empty:
        return
    st.subheader("Os que destoam no preço do grupo")
    st.caption("O preço unitário é muito maior que o preço típico (a mediana) "
               "dos códigos do mesmo grupo do modelo. `× o preço do grupo` = quantas vezes o preço típico ele "
               "custa; `z` = quantas vezes mais longe do típico do que o grupo costuma ficar (acima de 3 = entra aqui).")
    st.dataframe(outliers(groups), hide_index=True, width="stretch", column_config={
        "preco_unitario": st.column_config.NumberColumn("preço unitário", format="R$ %.2f"),
        "razao_preco_cluster": st.column_config.NumberColumn("× o preço do grupo", format="%.1f"),
        "z_preco_cluster": st.column_config.NumberColumn("z", format="%.1f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})

    st.subheader("Grupos × categorias")
    st.caption("Um grupo com quase tudo numa categoria (pct alto) = o texto e as regras dos rótulos "
               "concordam. Grupos misturados mostram onde as categorias e o texto se separam.")
    st.dataframe(cluster_summary(groups), hide_index=True, width="stretch", column_config={
        "pct_categoria_principal": st.column_config.NumberColumn("% na categoria principal", format="%.0f%%"),
        "preco_mediano": st.column_config.NumberColumn("preço mediano", format="R$ %.2f"),
        "custo_total": st.column_config.NumberColumn("custo total", format="R$ %.2f")})
    with st.expander("Quantos códigos de cada categoria há em cada grupo"):
        st.dataframe(category_by_cluster(groups), width="stretch")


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
