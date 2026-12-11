"""Abas do impacto dos prestadores (PP2) no app de custo: Internações, Variabilidade entre prestadores,
Sankey de prestadores e Prestador x procedimento. Só leem o processamento de impacto (IMPACTOS_PASTA, ou a
pasta "impactos" ao lado da de custos). Tudo que o usuário vê fica em português."""
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from trajectories.config.storage import IMPACT_PERIOD_COLUMN
from trajectories.core.formatting import PLOTLY_SEPARATORS, br_number, thousands
from trajectories.core.interface.tables import paged_table, styled
from trajectories.domains.clinical.interface import dictionary as clinical_dictionary
from trajectories.domains.cost.build.series import ALL_CANCERS
from trajectories.domains.impact.interface.intro import (tab_purpose, COLUMN_HELP, cut_help, hospitalization_guide,
                                                         providers_guide, sankey_guide, variability_guide)
from trajectories.domains.impact.query.analysis import (CANCERS, DEFAULT_RANK, ITEM_FILTER, NODES,
                                                        PATIENT_FILTER, RATIOS, VIEW_LABEL,
                                                        ProviderSankey, cancer_masks, cut_comparison,
                                                        eligible_providers, fixed_price, hospitalization_summary,
                                                        quantity_bars,
                                                        price_quantity_figure,
                                                        procedure_options, procedure_providers, provider_presence)
from trajectories.domains.impact.query.repository import ImpactRepository

CANCER_OPTIONS = [ALL_CANCERS, *CANCERS]
FORMATS = {"n_prestadores": "inteiro", "n_pacientes": "inteiro", "n_itens": "inteiro", "custo_total": "reais",
           "custo_medio_paciente": "reais", "desvio_padrao_paciente": "reais", "custo_medio_item": "reais",
           "itens_por_paciente": "decimal", "cv_entre_prestadores": "decimal", "razao_p90_p10": "decimal",
           "pacientes": "inteiro", "internados": "inteiro", "pct_internados": "pct", "internacoes": "inteiro",
           "mediana_dias_internado": "decimal", "pacientes_janela_completa": "inteiro",
           "custo_medio_janela": "reais", "mediana_custo_janela": "reais", "pct": "pct"}


# ---- pasta e leitura (em cache, renovado quando o processamento de impacto ou o código muda)
def impact_folder(cost_folder):
    """IMPACTOS_PASTA, senão a pasta "impactos" ao lado da de custos."""
    env = os.getenv("IMPACTOS_PASTA")
    return Path(env) if env else Path(cost_folder).parent / "impactos"


def impact_version(folder, code_version):
    manifest = Path(folder) / "manifesto.json"
    return (manifest.stat().st_mtime if manifest.exists() else 0, code_version)


@st.cache_resource
def load_impact(folder, version):
    return ImpactRepository(folder)


@st.cache_data(max_entries=32)
def comparison(folder, version, period, view, cancer, year, min_providers):
    return cut_comparison(load_impact(folder, version), period, view, cancer, year, min_providers)


@st.cache_data(max_entries=32)
def options(folder, version, period, view, cancer, year, min_providers, month=None):
    return procedure_options(load_impact(folder, version), period, view, cancer, year, min_providers, month)


@st.cache_data(max_entries=32)
def providers_of(folder, version, period, view, cod, cancer, cut, year):
    return procedure_providers(load_impact(folder, version), period, view, cod, cancer, cut, year)


@st.cache_data
def hospitalizations(folder, version):
    return hospitalization_summary(load_impact(folder, version))


@st.cache_data
def episode_days(folder, version):
    """Dias de cada internação dos pacientes com câncer (para o histograma)."""
    repo = load_impact(folder, version)
    p = repo.patients(columns=["id_pessoa", "cancer_pulmao", "cancer_prostata", "cancer_colorretal"])
    ids = p.loc[cancer_masks(p)[ALL_CANCERS].to_numpy(), "id_pessoa"]
    h = repo.hospitalizations()
    return h.loc[h["id_pessoa"].isin(ids), "dias"] if len(h) else pd.Series(dtype="int64")


@st.cache_resource(max_entries=8)
def load_sankey(folder, version, view, node, cancer):
    repo = load_impact(folder, version)
    p = repo.patients()
    cohort = p[cancer_masks(p)[cancer].to_numpy() & p["janela_internacao_completa"].to_numpy()]["id_pessoa"]
    presence = provider_presence(repo.sankey(view), repo.providers(view), node)
    return ProviderSankey(presence, cohort, repo.manifest["config"]["periodos_sankey"])


def columns(df, formats=None):
    """column_config com a descrição de cada coluna (as do impacto, depois as do app de custo)."""
    from trajectories.domains.cost.interface.dictionary import description
    specific = {c: COLUMN_HELP.get(c) or cut_help(c) or description(c) for c in df.columns}
    return clinical_dictionary.columns(df, formats, **{c: t for c, t in specific.items() if t})


# ---- controles comuns
def _period_labels(repo):
    labels = {"ano": "year", "mês": "month"}
    if repo.has_window():
        labels[f"{repo.manifest['janela_internacao']['meses']} meses após a 1ª internação"] = "window"
    return labels


def _months(repo, view):
    """Os meses com dado da visão, do 1º ao último ("AAAA-MM")."""
    span = repo.manifest.get("periodo", {}).get(view, {})
    if not span.get("primeiro_mes"):
        return []
    return [str(p) for p in pd.period_range(span["primeiro_mes"], span["ultimo_mes"], freq="M")]


def _month_label(month):
    return f"{month[5:7]}/{month[:4]}"


def filters(repo, key, periods=("year", "month", "window")):
    """Visão, período, ano (ou mês/ano, no mensal) e câncer. Devolve dict com view, period, year (None na
    janela), month ("AAAA-MM" no mensal, senão None) e cancer."""
    c1, c2, c3, c4 = st.columns([2, 2, 1, 1])
    view = c1.radio("Prestador", repo.views, format_func=VIEW_LABEL.get, horizontal=True, key=f"{key}::visao",
                    help="Profissional = quem pediu (requisitante); instituição = quem recebeu o pagamento "
                         "(recebedor).")
    labels = {k: v for k, v in _period_labels(repo).items() if v in periods}
    period = labels[c2.selectbox("Período", list(labels), key=f"{key}::periodo")]
    year = month = None
    if period == "month" and _months(repo, view):
        months = _months(repo, view)
        month = c3.selectbox("Mês", months, index=len(months) - 1, format_func=_month_label, key=f"{key}::mes",
                             help="A variabilidade é entre prestadores dentro do mês escolhido.")
        year = int(month[:4])
    elif period != "window":
        years = [int(y) for y in repo.manifest["anos"]]
        last = repo.last_month(view)
        default = years[-2] if last is not None and last.month < 12 and len(years) > 1 else years[-1]
        year = c3.selectbox("Ano", years, index=years.index(default), key=f"{key}::ano")
        if last is not None and year == last.year and last.month < 12:
            st.warning(f"**{year} é parcial**: os dados vão até {last:%m/%Y}. Compare com cuidado com os outros "
                       "anos (o custo total parece menor só por ter menos meses).")
    cancer = c4.selectbox("Câncer", CANCER_OPTIONS, key=f"{key}::cancer")
    return {"view": view, "period": period, "year": year, "month": month, "cancer": cancer}


def only_month(tab, month):
    """No mensal: só as linhas do mês escolhido ("AAAA-MM")."""
    col = IMPACT_PERIOD_COLUMN["month"]
    if month is None or tab.empty:
        return tab
    return tab[pd.to_datetime(tab[col]).dt.strftime("%Y-%m") == month].reset_index(drop=True)


def cut_filters(period, where_patient, where_item, key):
    """Os dois filtros em cascata: o paciente (todos, não internado, internado) e, só do internado, os itens
    (todos, feitos na internação, feitos fora). Na janela da internação todos são internados: só os itens.
    Devolve o recorte (coluna recorte)."""
    if period == "window":
        where_patient.selectbox("Paciente", ["internado"], disabled=True, key=f"{key}::paciente_janela",
                                help="Na janela a partir da 1ª internação, todos os pacientes foram internados.")
        patient = "paciente_internado"
    else:
        patient = where_patient.selectbox(
            "Paciente", list(PATIENT_FILTER), format_func=PATIENT_FILTER.get, key=f"{key}::paciente",
            help="internado = teve alguma internação; não internado = nunca foi internado.")
    if patient != "paciente_internado":
        where_item.selectbox("Itens", ["todos os itens"], disabled=True, key=f"{key}::itens_todos",
                             help="Separar os itens feitos na internação ou fora só existe para o paciente "
                                  "internado.")
        return patient
    item = where_item.selectbox("Itens", list(ITEM_FILTER), format_func=ITEM_FILTER.get, key=f"{key}::itens",
                                help="Do paciente internado: todos os itens, só os feitos durante uma internação "
                                     "dele ou só os feitos fora (o ambulatório de quem já foi internado).")
    return "geral" if period == "window" and item == "paciente_internado" else item


def _no_window(repo):
    if not repo.has_window():
        st.info("Este processamento de impacto é anterior à janela da 1ª internação e ao Sankey. Refaça com "
                "`python main.py impact process` (a leitura do recebedor já feita é aproveitada).")
        return True
    return False


def _cut_bars(top, sides, title, caption):
    """Barras do custo médio por paciente de alguns recortes lado a lado, por procedimento."""
    sides = [(col, label) for col, label in sides if col in top]
    long = pd.concat([top[["procedimento", col]].rename(columns={col: "custo"}).assign(recorte=label)
                      for col, label in sides], ignore_index=True)
    long["procedimento"] = long["procedimento"].fillna("").str.slice(0, 45)
    fig = px.bar(long, x="custo", y="procedimento", color="recorte", barmode="group", orientation="h",
                 labels={"custo": "custo médio por paciente (R$)", "procedimento": ""},
                 title=f"{title} (os 15 procedimentos de maior custo total)")
    fig.update_layout(separators=PLOTLY_SEPARATORS, height=650, yaxis=dict(autorange="reversed"),
                      legend_title_text="")
    st.plotly_chart(fig, width="stretch")
    st.caption(caption)


# ---- abas
def variability_tab(folder, version):
    repo = load_impact(folder, version)
    window_months = repo.manifest.get("janela_internacao", {}).get("meses", 12)
    tab_purpose("variability")
    variability_guide(window_months)
    f = filters(repo, "var")
    min_providers = st.number_input("Mín. de prestadores", 2, 100, 3, key="var::min",
                                    help="Só os procedimentos com pelo menos este nº de prestadores no geral.")
    tab = comparison(folder, version, f["period"], f["view"], f["cancer"], f["year"], int(min_providers))
    # a variabilidade é ENTRE prestadores dentro de um mês: só o mês escolhido nos filtros
    tab = only_month(tab, f["month"])
    if tab.empty:
        st.info("Nenhum procedimento com esses filtros.")
        return
    ratios = [r for r in RATIOS if r in tab]
    ratio_label = {"razao_internado_nao_internado": "Razão mediana internado ÷ não internado",
                   "razao_na_fora_internacao": "Razão mediana (internado) na internação ÷ fora"}
    m = st.columns(2 + len(ratios))
    m[0].metric("Procedimentos comparados", thousands(tab["cod_prod_med"].nunique()))
    m[1].metric("CV mediano (todos os pacientes)", br_number(tab["cv_entre_prestadores"].median(), 2) or "-")
    for col, r in zip(m[2:], ratios):
        col.metric(ratio_label[r], br_number(tab[r].median(), 2) or "-")

    # três partes, cada uma com a sua tabela: todos os pacientes, o paciente (gráfico 1) e o internado (gráfico 2)
    fmt = {**FORMATS, **{c: "reais" for c in tab if c.startswith("custo_medio_paciente_")},
           **{c: "inteiro" for c in tab if c.startswith(("n_pacientes_", "n_prestadores_"))},
           **{c: "decimal" for c in tab if c.startswith(("cv_", "razao_"))}}
    key = f"var::{f}::{min_providers}"
    order = (" no mês escolhido" if f["period"] == "month" else "") + ", do maior custo total para o menor"
    top = tab.head(15)

    st.subheader("Todos os pacientes: a variabilidade entre prestadores")
    st.caption(f"Uma linha por procedimento{order}. O **CV** e a **razão p90/p10** medem o quanto o custo médio "
               "por paciente muda de um prestador para outro no mesmo procedimento. Passe o mouse no cabeçalho "
               "para ver o que é cada coluna.")
    _cut_table(tab, ["n_prestadores", "n_pacientes", "custo_total", "custo_medio_paciente",
                     "cv_entre_prestadores", "razao_p90_p10"], f"{key}::geral", fmt,
               period_col=IMPACT_PERIOD_COLUMN["month"] if f["period"] == "month" else None)

    if f["period"] != "window":
        # 1) o paciente inteiro (todos os itens do período): a internação torna o paciente mais caro?
        st.subheader("1. O paciente: não internado x internado")
        _cut_bars(top, [("custo_medio_paciente", "todos os pacientes"),
                        ("custo_medio_paciente_nao_internado", "não internado"),
                        ("custo_medio_paciente_internado", "internado")],
                  "O paciente: todos x não internado x internado",
                  "Cada paciente com todos os itens do procedimento no período. Compare **não internado** "
                  "com **internado**: o paciente que teve internação custa mais no procedimento? **Todos** "
                  "é a média dos dois, ponderada pelos pacientes.")
        st.caption(f"Os mesmos procedimentos{order}, com o não internado e o internado lado a lado: primeiro o "
                   "custo médio por paciente e a razão, depois os pacientes, os prestadores e o CV de cada um.")
        _cut_table(tab, _side_columns(["nao_internado", "internado"], "razao_internado_nao_internado"),
                   f"{key}::paciente", fmt)

    # 2) só o internado: os itens dele divididos em feitos na internação e fora (pedaços do mesmo paciente)
    window = f["period"] == "window"
    whole = "custo_medio_paciente" if window else "custo_medio_paciente_internado"
    st.subheader(("" if window else "2. ") + "Só o paciente internado: os itens na x fora da internação")
    _cut_bars(top, [(whole, "todos os itens"),
                    ("custo_medio_paciente_na_internacao", "feitos na internação"),
                    ("custo_medio_paciente_fora_internacao", "feitos fora da internação")],
              "Só o paciente internado: os itens na x fora da internação",
              "Os itens do **mesmo** paciente internado divididos em dois pedaços: cada pedaço é só uma parte "
              "do custo dele, por isso pode ficar bem abaixo de **todos os itens**. Ex.: o internado faz 10 "
              "consultas no ano e 1 cai num dia de internação, então **na internação** conta só essa 1. "
              "Procedimento só de internação (visita hospitalar, UTI, cirurgia) não tem **fora**. A "
              "comparação **na x fora** faz sentido nos procedimentos feitos nos dois (TC, PET, radioterapia).")
    st.caption(f"Os mesmos procedimentos{order}, só do paciente internado: **{whole}** = todos os itens dele"
               + ("" if window else " (a mesma coluna da tabela 1)") + "; depois os feitos na internação e "
               "fora, lado a lado. Célula vazia = o procedimento não foi feito naquele pedaço.")
    _cut_table(tab, [whole] + _side_columns(["na_internacao", "fora_internacao"], "razao_na_fora_internacao"),
               f"{key}::internado", fmt)


def _side_columns(suffixes, ratio):
    """As colunas de dois recortes lado a lado: custo médio, a razão, pacientes, prestadores e CV."""
    cols = [f"custo_medio_paciente_{s}" for s in suffixes] + [ratio]
    for measure in ("n_pacientes", "n_prestadores", "cv"):
        cols += [f"{measure}_{s}" for s in suffixes]
    return cols


def _cut_table(tab, measures, key, fmt, period_col=None):
    """Uma das tabelas da variabilidade: o procedimento e só as colunas daquela parte."""
    first = ["cod_prod_med", "procedimento", "rotulo", "categoria"] + ([period_col] if period_col else [])
    cols = [c for c in dict.fromkeys(first + measures) if c in tab]
    paged_table(tab[cols], key, columns, fmt, noun="procedimentos")


def providers_tab(folder, version):
    repo = load_impact(folder, version)
    tab_purpose("providers")
    providers_guide()
    f = filters(repo, "pp")
    c1, c2, c3, c4 = st.columns([1, 1, 1, 3])
    cut = cut_filters(f["period"], c1, c2, "pp")
    min_providers = c3.number_input("Mín. de prestadores", 2, 100, 3, key="pp::min")
    opts = options(folder, version, f["period"], f["view"], f["cancer"], f["year"], int(min_providers), f["month"])
    if not opts:
        st.info("Nenhum procedimento com esses filtros.")
        return
    cod = c4.selectbox("Procedimento (do maior custo total para o menor)", list(opts), format_func=opts.get,
                       key="pp::cod")
    # os prestadores do procedimento comparados dentro do mês escolhido nos filtros
    tab = only_month(providers_of(folder, version, f["period"], f["view"], cod, f["cancer"], cut, f["year"]),
                     f["month"])
    if tab.empty:
        st.info("Nenhum prestador deste procedimento neste recorte.")
        return
    m = st.columns(4)
    m[0].metric("Prestadores", thousands(len(tab)))
    m[1].metric("Pacientes (soma dos prestadores)", thousands(tab["n_pacientes"].sum()))
    mean = tab["custo_medio_paciente"]
    m[2].metric("Custo médio por paciente (mediana)", br_number(mean.median(), 2, "R$ ") or "-")
    cv = mean.std() / mean.mean() if len(tab) > 1 and mean.mean() else None
    m[3].metric("CV entre prestadores", br_number(cv, 2) or "-")

    g1, g2 = st.columns([1, 3])
    min_patients = int(g1.number_input(
        "Mín. de pacientes por prestador", 1, 10_000, 5, key="pp::min_pac",
        help="Prestador com 1 ou 2 pacientes tem custo médio instável (um paciente caro muda tudo). Vale para "
             "o gráfico e a tabela; os números do topo usam todos os prestadores."))
    n_eligible = len(eligible_providers(tab, min_patients))
    rank = (1, n_eligible)
    if n_eligible > 1:
        # a chave muda com o procedimento e o filtro: a faixa volta para os mais caros
        rank = g2.slider(
            "Prestadores mostrados (posição no ranking: 1 = o mais caro)", 1, n_eligible,
            (1, min(DEFAULT_RANK, n_eligible)), key=f"pp::faixa::{f}::{cut}::{cod}::{min_patients}",
            help="Ordem pelo custo médio por paciente, do mais caro para o mais barato. Com milhares de "
                 "prestadores o gráfico vira uma nuvem: escolha uma faixa (ex.: 1 a 50 = os 50 mais caros; "
                 "51 a 100 = os seguintes). Vale para o gráfico e a tabela.")
    if fixed_price(tab, min_patients):
        # preço de tabela (ex.: consulta do profissional): o eixo do preço não diz nada, só a quantidade
        fig, shown, price = quantity_bars(tab, f"{opts[cod]} — itens por paciente de cada prestador",
                                          min_patients, rank)
        st.info(f"Neste procedimento o **preço por item é o mesmo** para todos os prestadores "
                f"({br_number(price, 2, 'R$ ')}: o valor de tabela corrigido pela inflação). A diferença de custo entre eles é só de "
                "**quantidade**, então em vez do preço x quantidade o gráfico mostra quantos itens por "
                "paciente cada prestador faz.")
        st.plotly_chart(fig, width="stretch")
        st.caption(f"Uma barra por prestador: do {thousands(rank[0])}º ao {thousands(rank[0] + shown - 1)}º mais "
                   f"caro (custo médio por paciente) dos {thousands(n_eligible)} com {thousands(min_patients)} "
                   "pacientes ou mais. Barra maior = mais itens por paciente (com o mesmo preço, é o que faz o "
                   "prestador custar mais por paciente). Tracejado: a mediana de todos. Mova a faixa para ver os "
                   "seguintes.")
        _providers_table(tab, min_patients, rank, f"pp::{f}::{cut}::{cod}")
        return
    fig, shown, outside = price_quantity_figure(tab, f"{opts[cod]} — cada ponto é um prestador",
                                                min_patients, rank)
    if fig is None:
        st.info(f"Nenhum prestador com {thousands(min_patients)} pacientes ou mais: diminua o mínimo.")
    else:
        st.plotly_chart(fig, width="stretch")
        st.caption(f"{thousands(shown)} prestadores no gráfico: do {thousands(rank[0])}º ao "
                   f"{thousands(rank[0] + shown - 1)}º mais caro (custo médio por paciente) dos "
                   f"{thousands(n_eligible)} com {thousands(min_patients)} pacientes ou mais"
                   + (f"; {thousands(outside)} com valores extremos ficam fora da área (abaixo do percentil 1 "
                      "ou acima do 99): estão na tabela" if outside else "")
                   + ". Os eixos não começam no zero: olhem os valores nos eixos"
                   + ". À direita: mais itens por paciente (quantidade). Mais alto: mais caro por item (preço). "
                   "Tracejado: as medianas de TODOS os prestadores com o mínimo de pacientes (não só da faixa). "
                   "Tamanho: nº de pacientes.")
    _providers_table(tab, min_patients, rank, f"pp::{f}::{cut}::{cod}")


def _providers_table(tab, min_patients, rank, key):
    """A tabela dos prestadores do procedimento: os mais caros primeiro (custo médio por paciente), só a
    faixa do ranking do gráfico; com a opção, todos os prestadores."""
    st.subheader("Os prestadores mais caros")
    ranked = eligible_providers(tab, min_patients)
    if st.toggle("Mostrar todos os prestadores (sem o mínimo de pacientes e sem a faixa)", value=False,
                 key=f"{key}::todos"):
        out = tab.sort_values(["custo_medio_paciente", "id_prestador"], ascending=[False, True], kind="stable")
        st.caption(f"Todos os {thousands(len(out))} prestadores do procedimento, do mais caro (custo médio por "
                   "paciente) para o mais barato.")
    else:
        out = ranked.iloc[rank[0] - 1:rank[1]].copy()
        out.insert(0, "posicao", range(rank[0], rank[0] + len(out)))
        st.caption(f"Do {thousands(rank[0])}º ao {thousands(rank[0] + len(out) - 1)}º mais caro (custo médio por "
                   f"paciente) dos {thousands(len(ranked))} prestadores com {thousands(min_patients)} pacientes ou "
                   f"mais ({thousands(len(tab))} no total). A mesma faixa do gráfico: mude em **Prestadores "
                   "mostrados**.")
    if out.empty:
        st.info(f"Nenhum prestador com {thousands(min_patients)} pacientes ou mais: diminua o mínimo.")
        return
    paged_table(out.reset_index(drop=True), key, columns, {**FORMATS, "posicao": "inteiro"}, noun="prestadores")


def hospitalizations_tab(folder, version):
    repo = load_impact(folder, version)
    man = repo.manifest
    window = man.get("janela_internacao", {})
    hospitalization_guide(window.get("meses", 12))
    m = st.columns(4)
    m[0].metric("Pacientes internados", thousands(man["n_pacientes_internados"]))
    m[1].metric("Internações", thousands(man["n_internacoes"]))
    m[2].metric("Janela após a 1ª internação", f"{window.get('meses', '-')} meses")
    m[3].metric("1ª internação até", pd.Timestamp(window["ultima_internacao_com_janela_completa"]).strftime("%d/%m/%Y")
                if window else "-",
                help="Última data de 1ª internação com a janela inteira dentro dos dados (fim dos dados: "
                     f"{window.get('fim_dos_dados', '-')}).")
    if _no_window(repo):
        return
    st.subheader("Por câncer")
    summary = hospitalizations(folder, version)
    st.dataframe(styled(summary, FORMATS), hide_index=True, width="stretch", column_config=columns(summary, FORMATS))
    days = episode_days(folder, version)
    if len(days):
        fig = px.histogram(days.clip(upper=30).rename("dias"), x="dias", nbins=30,
                           title="Dias de cada internação dos pacientes com câncer (30 = 30 ou mais)")
        fig.update_layout(separators=PLOTLY_SEPARATORS, yaxis_title="internações", height=380)
        st.plotly_chart(fig, width="stretch")


def sankey_tab(folder, version):
    repo = load_impact(folder, version)
    if _no_window(repo):
        return
    windows = repo.manifest["config"]["periodos_sankey"]
    sankey_guide(windows)
    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    view = c1.radio("Prestador", repo.views, format_func=VIEW_LABEL.get, horizontal=True, key="sk::visao")
    node = c2.selectbox("Mostrar", list(NODES), format_func=NODES.get, key="sk::no")
    cancer = c3.selectbox("Câncer", CANCER_OPTIONS, key="sk::cancer")
    top_k = c4.slider("Prestadores por período", 3, 15, 8, key="sk::top")
    analysis = load_sankey(folder, version, view, node, cancer)
    if not analysis.base:
        st.info("Nenhum paciente com câncer internado com a janela inteira nos dados.")
        return

    prefix = f"sk::filtro::{view}::{node}::{cancer}"
    boxes = {w: f"{prefix}::{w}" for w in windows}
    chosen = [(w, r) for w, k in boxes.items() for r in st.session_state.get(k, [])]
    base = analysis.ranking([], top=None)
    st.markdown(f"**Filtrar os pacientes** ({NODES[node].lower()})")
    st.caption("Escolha, no período, quem atendeu o paciente: ficam só os pacientes atendidos por ele naquele "
               "período. Caixa vazia = sem filtro. Com mais de uma escolha, o paciente precisa ter passado por "
               "**todas**.")
    for col, (window, key) in zip(st.columns(len(boxes)), boxes.items()):
        col.multiselect(window, base.loc[base["janela"].astype(str) == window, "rotulo"].tolist(), key=key,
                        placeholder="todos os pacientes")
    n = len(analysis.patients(chosen))
    st.markdown(f"**{thousands(n)} pacientes** no filtro.")
    st.plotly_chart(analysis.figure(chosen, top_k), width="stretch")

    st.subheader(f"{NODES[node]}: os mais frequentes por período")
    st.caption("Quantos pacientes do filtro tiveram cada um no período (com qualquer custo, não só o maior).")
    rk = analysis.ranking(chosen, top=top_k)
    for col, window in zip(st.columns(len(windows)), windows):
        part = rk.loc[rk["janela"].astype(str) == window, ["rotulo", "pacientes", "pct"]]
        col.markdown(f"**{window}**")
        if part.empty:
            col.caption("Ninguém neste período.")
            continue
        col.dataframe(styled(part, FORMATS), hide_index=True, width="stretch", column_config=columns(part, FORMATS))


TABS = {"Internações": hospitalizations_tab, "Variabilidade entre prestadores": variability_tab,
        "Prestador × procedimento": providers_tab, "Sankey de prestadores": sankey_tab}


def render(name, cost_folder, code_version):
    """Uma aba do impacto; se não houver processamento de impacto, diz como gerar."""
    folder = impact_folder(cost_folder)
    if not (folder / "manifesto.json").exists():
        st.info(f"Ainda não há processamento de impacto dos prestadores em `{folder}`. Gere com "
                "`python main.py impact process` (depois do cost) ou defina IMPACTOS_PASTA no .env.")
        return
    version = impact_version(folder, code_version)
    if not load_impact(str(folder), version).has_current_cuts():
        st.info("Este processamento de impacto usa os recortes antigos de internação. Refaça com "
                "`python main.py impact process` (a leitura do recebedor já feita é aproveitada).")
        return
    st.fragment(TABS[name])(str(folder), version)
