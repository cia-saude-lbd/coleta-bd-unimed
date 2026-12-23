"""Aba "Medicamentos e materiais" do app de custo: o resultado da imputação do custo de medicamento e
material (`main.py cost prices` e `cost impute`). Só lê o que a imputação gravou: o manifesto de
imputacao/ (resumo, cobertura por tipo e ano, o que ficou FORA, códigos fracionados) e a tabela de
precos_publicos/ (o preço de cada código). Textos em português."""
import pandas as pd
import streamlit as st

from trajectories.core.formatting import PLOTLY_SEPARATORS, br_number, thousands
from trajectories.core.interface.tables import paged_table, styled
from trajectories.domains.cost.build.drug_prices.price_table import OUTPUT as PRICE_TABLE, PRICES_FOLDER
from trajectories.domains.cost.build.inflation import FROM_EXECUTANTE
from trajectories.domains.cost.interface.dictionary import columns
from trajectories.domains.cost.query.repository import IMPUTED_COLORS, CostRepository

NO_PRICE = "sem preço"
TYPES = list(IMPUTED_COLORS)                    # MEDICAMENTO, MATERIAL
PRICE_COLUMNS = ["cod_prod_med", "procedimento", "tipo", "n_itens", "fonte", "referencia", "medida",
                 "preco_unitario", "preco_tabela", "preco_min", "preco_max", "n_candidatos", "pontuacao",
                 "mes_preco", "motivo_sem_preco"]
FORMATS = {"linhas": "inteiro", "linhas_com_custo_imputado": "inteiro", "pct_com_custo_imputado": "pct",
           "linhas_qtd_executante": "inteiro", "pct_qtd_executante": "pct", "custo_impu_tabela": "reais",
           "custo_impu_corrigido": "reais", "custo_por_linha": "reais", "qtd": "decimal", "itens": "inteiro",
           "linhas_com_preco": "inteiro", "custo_tabela_que_teria": "reais", "custo_corrigido_que_teria": "reais",
           "n_linhas": "inteiro", "pct_linhas_qtd_alta": "pct", "n_itens": "inteiro", "n_candidatos": "inteiro",
           "preco_unitario": "preco", "preco_tabela": "preco", "preco_min": "preco", "preco_max": "preco",
           "pontuacao": "decimal", "n_codigos": "inteiro", "pct_itens_do_tipo": "pct"}

GUIDE = """
**Por que imputar.** Na view requisitante, todo medicamento e material vem **sem valor** (-1). Para que eles
entrem no custo, cada código ganha um **preço público** e cada linha, uma **quantidade**:

    custo_impu_med_mat = preço do código (preco_tabela) × quantidade
    custo = (custo_tabela + custo_impu_med_mat) × fator do mês (IPCA)

**1. O preço (`cost prices`).** Um preço por código, pela 1ª regra que funcionar:

| Fonte | Como |
|---|---|
| `cmed_registro` | o código é da TUSS 20 (ANS) e a descrição bate; o registro na Anvisa leva à apresentação da CMED |
| `cmed_nome` | a descrição vira substância + dose + via; o preço é a mediana das apresentações iguais da CMED |
| `bps` | a compra pública mais parecida no Banco de Preços em Saúde (2023–2024), com os mesmos números e uma unidade que converte |

Da CMED (jun/2025) usamos o **PF** (preço fábrica): é um **teto**, e o preço pago costuma ser menor. O preço é
o de **1 unidade como a Unimed descreve o item** (1 ampola, 1 comprimido, ou o "(CADA 1 MILILITRO)") e é
levado a jan/2015 (÷ fator do IPCA): fica na escala do `custo_tabela`. O código sem preço continua sem valor.

**2. A quantidade (`cost impute`).** O requisitante não tem quantidade; a executante tem
(`qtd_producao_item`). As duas ligam pela **solicitação + código** (`id_solic` + `cod_prod_med`):

| Situação | Quantidade (`qtd_impu_med_mat`) | `qtd_veio_da_executante` |
|---|---|---|
| o item liga com a executante | a soma da executante (estorno com o sinal), dividida entre as linhas do requisitante do mesmo item | True |
| linha do requisitante sem solicitação (~0,7%) | 1 | False |
| código **cobrado em fração** (mL, gota, UI, grama, dose) | 1 (a executante traz 500 numa AMINOVEN de 500 mL: daria 500 frascos) | False |
| **linha da executante sem solicitação (~0,8%)** | **fica FORA do custo** (para não duplicar o que talvez já esteja no requisitante) | — |

**3. Onde entra.** O custo imputado (corrigido) soma no `custo` do item e no **custo total do mês do
paciente**: nos gráficos por câncer, na aba Paciente e na PP2 (visão do profissional, se o impacto foi
processado depois do `cost impute`). Os nomes das colunas não mudaram, só os valores.
"""


@st.cache_data
def _imputation(folder, version):
    return CostRepository(folder).imputation()


@st.cache_data
def _prices(folder, version):
    return CostRepository(folder).public_prices()


def _pct(part, total):
    return (100 * part / total.where(total > 0)).round(1)


def _reais(v):
    return br_number(v, 2, "R$ ") or "-"


def _coverage(info):
    """A cobertura do manifesto (tipo × ano × qtd_veio_da_executante) como DataFrame. Manifesto de antes da
    coluna qtd_impu_med_mat: a flag se chamava qtd_executante."""
    cov = pd.DataFrame(info.get("cobertura") or []).rename(columns={"qtd_executante": FROM_EXECUTANTE})
    if cov.empty:
        return cov
    cov[FROM_EXECUTANTE] = cov[FROM_EXECUTANTE].astype(bool)
    return cov


def _by(cov, keys):
    """Linhas, com custo imputado, com a quantidade da executante e o custo, agrupados por `keys`."""
    g = cov.assign(linhas_qtd_executante=cov["linhas"].where(cov[FROM_EXECUTANTE], 0)) \
        .groupby(keys)[["linhas", "linhas_com_preco", "linhas_qtd_executante", "custo_impu_tabela",
                        "custo_impu_corrigido"]].sum().reset_index()
    g = g.rename(columns={"linhas_com_preco": "linhas_com_custo_imputado"})
    g.insert(g.columns.get_loc("linhas_com_custo_imputado") + 1, "pct_com_custo_imputado",
             _pct(g["linhas_com_custo_imputado"], g["linhas"]))
    g.insert(g.columns.get_loc("linhas_qtd_executante") + 1, "pct_qtd_executante",
             _pct(g["linhas_qtd_executante"], g["linhas"]))
    g["custo_por_linha"] = (g["custo_impu_corrigido"] / g["linhas_com_custo_imputado"].where(
        g["linhas_com_custo_imputado"] > 0)).round(2)
    return g


def _table(df, **specific):
    st.dataframe(styled(df, FORMATS), hide_index=True, width="stretch",
                 column_config=columns(df, formats=FORMATS, **specific))


def _cards(info):
    total = info.get("linhas_med_mat", 0)
    priced = info.get("linhas_com_custo_imputado", 0)
    executante = info.get("linhas_qtd_executante", 0)
    pct = (lambda n: f" ({100 * n / total:.0f}%)") if total else (lambda n: "")
    c = st.columns(5)
    c[0].metric("Linhas de med/mat", thousands(total),
                help="Linhas de medicamento e material sem valor na view requisitante (as que a imputação tenta "
                     "preencher)")
    c[1].metric("Com custo imputado", thousands(priced) + pct(priced),
                help="O código tem preço público: a linha ganhou custo e entrou no custo do paciente")
    c[2].metric("Quantidade da executante", thousands(executante) + pct(executante),
                help="qtd_veio_da_executante = True. As demais contam 1 unidade (sem ligação ou cobradas em fração)")
    c[3].metric("Custo imputado (R$)", _reais(info.get("custo_impu_corrigido_total")),
                help="Soma do custo imputado, corrigido pela inflação do mês: é o que entrou no custo total")
    c[4].metric("Fracionados contados 1", thousands(info.get("linhas_fracionadas_contadas_1", 0)),
                help=f"Linhas de {thousands(info.get('codigos_fracionados', 0))} códigos cobrados em fração (mL, "
                     "gota, UI, grama, dose): a quantidade da executante é ignorada e cada linha conta 1")


def _left_out(info):
    """O aviso dos ~1% FORA (as linhas da executante sem solicitação): sempre visível."""
    out = info.get("fora_executante_sem_solicitacao") or {}
    counts = info.get("executante") or {}
    lines, total = out.get("linhas", 0), counts.get("executante_med_mat_linhas")
    share = f" ({100 * lines / total:.1f}% das {thousands(total)} linhas de med/mat da executante)" if total else ""
    st.warning(f"**Ficou FORA do custo: {thousands(lines)} linhas da executante sem solicitação{share}**, que "
               f"custariam **{_reais(out.get('custo_corrigido_que_teria'))}** (corrigido). Não entram para não "
               "duplicar o consumo que talvez já esteja no requisitante. É pouco em %, mas é muito valor numa "
               "base deste tamanho: lembre disso ao ler o custo de medicamento e material.", icon="⚠️")


def _year_figure(by_year):
    import plotly.graph_objects as go
    fig = go.Figure()
    for kind in TYPES:
        t = by_year[by_year["tipo"].eq(kind)]
        if t.empty:
            continue
        fig.add_trace(go.Bar(
            x=t["ano"], y=t["custo_impu_corrigido"], name=kind.lower(), marker_color=IMPUTED_COLORS[kind],
            customdata=t[["linhas_com_custo_imputado", "pct_com_custo_imputado"]].to_numpy(),
            hovertemplate="R$ %{y:,.2f}<br>linhas com custo: %{customdata[0]:,} (%{customdata[1]:.1f}%)"
                          "<extra>%{fullData.name}</extra>"))
    fig.update_layout(barmode="stack", height=380, hovermode="x unified", separators=PLOTLY_SEPARATORS,
                      yaxis_title="custo imputado por ano (R$, corrigido)", xaxis=dict(dtick=1, tickformat="d"),
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15))
    return fig


def _prices_section(prices, price_info, fractional):
    st.subheader("O preço de cada código")
    found = price_info.get("gerado_em")
    st.caption(f"Tabela de `cost prices`{f' (gerada em {found})' if found else ''}: 1 linha por código de "
               "medicamento e material da base. O preço que multiplica a quantidade é o `preco_tabela`.")
    cov = pd.DataFrame(price_info.get("cobertura") or [])
    if len(cov):
        st.markdown("**Cobertura por fonte** (em linhas do requisitante)")
        _table(cov, n_itens="Nº de linhas do requisitante com códigos desta fonte")
    c1, c2 = st.columns(2)
    kind = c1.selectbox("Tipo", ["todos", *TYPES], key="precos::tipo")
    sources = [s for s in prices["fonte"].dropna().unique()]
    source = c2.selectbox("Fonte", ["todas", *sorted(sources), NO_PRICE], key="precos::fonte")
    t = prices[[c for c in PRICE_COLUMNS if c in prices]]
    if kind != "todos":
        t = t[t["tipo"].eq(kind)]
    if source == NO_PRICE:
        t = t[t["fonte"].isna()]
    elif source != "todas":
        t = t[t["fonte"].eq(source)]
    paged_table(t.reset_index(drop=True), "precos", columns, FORMATS, noun="códigos")

    st.subheader("Códigos cobrados em fração (contam 1)")
    st.caption("O preço é o de 1 frasco, bisnaga ou frasco-ampola, mas a executante cobra o item em mL, gota, UI, "
               "grama ou dose. Nesses códigos a quantidade da executante é ignorada e cada linha conta 1 "
               "(subestima, mas não explode). Regra: em UI, sempre; com conteúdo (>= 5 mL ou >= 10 g) ou "
               "\"(CADA <unidade>)\", quando metade ou mais das linhas da executante tem quantidade >= 5.")
    if fractional.empty:
        st.info("Nenhum código cobrado em fração.")
    else:
        paged_table(fractional, "fracionados", columns, FORMATS, noun="códigos")


def _render(folder, versions):
    info = _imputation(folder, versions["imputacao"])
    prices, price_info = _prices(folder, versions["precos"])
    with st.expander("Como o custo de medicamento e material é imputado", expanded=False):
        st.markdown(GUIDE)
    if info is None:
        st.info("A imputação de medicamento e material não está neste processamento. Rode "
                "`python main.py cost prices` e depois `python main.py cost impute` (rodar `cost process` de "
                "novo apaga a imputação).")
        if prices is not None:
            _prices_section(prices, price_info or {}, pd.DataFrame())
        return

    st.caption(f"Imputação gerada em {info.get('gerado_em', '-')}. Custos corrigidos pela inflação (IPCA, como o "
               "resto do app).")
    _cards(info)
    _left_out(info)

    cov = _coverage(info)
    if len(cov):
        st.subheader("Por tipo, no período inteiro")
        _table(_by(cov, ["tipo"]))
        st.subheader("Custo imputado por ano")
        by_year = _by(cov, ["ano", "tipo"])
        st.plotly_chart(_year_figure(by_year), width="stretch")
        st.caption("Medicamento e material empilhados; a altura é o custo imputado do ano (corrigido) que entrou "
                   "no custo dos pacientes. O último ano dos dados é parcial. A tabela abaixo tem os números.")
        _table(by_year)
        st.markdown("**Pela origem da quantidade** (True = da executante; False = o padrão, 1)")
        _table(_by(cov, ["tipo", FROM_EXECUTANTE]).drop(columns=["linhas_qtd_executante", "pct_qtd_executante"]))

    st.subheader("O que ficou fora do custo")
    unlinked = pd.DataFrame(info.get("fora_executante_sem_solicitacao_por_ano") or [])
    st.markdown("**Linhas da executante sem solicitação**, por ano (não entram no custo)")
    if unlinked.empty:
        st.info("Nenhuma.")
    else:
        _table(unlinked)
    only = pd.DataFrame(info.get("so_executante_com_solicitacao") or [])
    st.markdown("**Itens da executante com solicitação que não estão no requisitante** (não entram no custo; "
                "medido: praticamente nenhum)")
    if only.empty:
        st.info("Nenhum.")
    else:
        _table(only)

    fractional = pd.DataFrame(info.get("lista_codigos_fracionados") or [])
    if prices is not None:
        _prices_section(prices, price_info or {}, fractional)
    elif len(fractional):
        st.subheader("Códigos cobrados em fração (contam 1)")
        paged_table(fractional, "fracionados", columns, FORMATS, noun="códigos")


def render(folder, code_version):
    """A aba inteira; sem a imputação, diz como gerar (e mostra a tabela de preços, se já existe)."""
    repo = CostRepository(folder)
    imputed = repo.layout.manifest
    price_table = repo.layout.root / PRICES_FOLDER / PRICE_TABLE
    versions = {"imputacao": (imputed.stat().st_mtime if imputed.exists() else 0, code_version),
                "precos": (price_table.stat().st_mtime if price_table.exists() else 0, code_version)}
    st.fragment(_render)(str(folder), versions)
