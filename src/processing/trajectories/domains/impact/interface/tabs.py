"""Abas do impacto dos prestadores (PP2) no app de custo: Variabilidade entre prestadores, Prestador x
procedimento, Internações e Sankey de prestadores. Só leem o processamento de impacto (IMPACTOS_PASTA, ou a
pasta "impactos" ao lado da de custos). Tudo que o usuário vê fica em português."""
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from trajectories.core.formatting import PLOTLY_SEPARATORS, br_number, thousands
from trajectories.core.interface.tables import paged_table, styled
from trajectories.domains.clinical.interface import dictionary as clinical_dictionary
from trajectories.domains.cost.build.series import ALL_CANCERS
from trajectories.domains.impact.interface.intro import (COLUMN_HELP, cut_help, hospitalization_guide,
                                                         providers_guide, sankey_guide, variability_guide)
from trajectories.domains.impact.query.analysis import (CANCERS, CUT_LABEL, NODES, SPLITS, VIEW_LABEL,
                                                        ProviderSankey, cancer_masks, cut_comparison,
                                                        hospitalization_summary, procedure_options,
                                                        procedure_providers, provider_presence)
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
def comparison(folder, version, period, view, cancer, year, split, min_providers):
    return cut_comparison(load_impact(folder, version), period, view, cancer, year, split, min_providers)


@st.cache_data(max_entries=32)
def options(folder, version, period, view, cancer, year, min_providers):
    return procedure_options(load_impact(folder, version), period, view, cancer, year, min_providers)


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
    specific = {c: COLUMN_HELP.get(c) or cut_help(c, CUT_LABEL) or description(c) for c in df.columns}
    return clinical_dictionary.columns(df, formats, **{c: t for c, t in specific.items() if t})


# ---- controles comuns
def _period_labels(repo):
    labels = {"ano": "year", "mês": "month"}
    if repo.has_window():
        labels[f"{repo.manifest['janela_internacao']['meses']} meses após a 1ª internação"] = "window"
    return labels


def filters(repo, key, periods=("year", "month", "window")):
    """Visão, período, ano e câncer. Devolve dict com view, period, year (None na janela) e cancer."""
    c1, c2, c3, c4 = st.columns([2, 2, 1, 1])
    view = c1.radio("Prestador", repo.views, format_func=VIEW_LABEL.get, horizontal=True, key=f"{key}::visao",
                    help="Profissional = quem pediu (requisitante); instituição = quem recebeu o pagamento "
                         "(recebedor).")
    labels = {k: v for k, v in _period_labels(repo).items() if v in periods}
    period = labels[c2.selectbox("Período", list(labels), key=f"{key}::periodo")]
    year = None
    if period != "window":
        years = [int(y) for y in repo.manifest["anos"]]
        last = repo.last_month(view)
        default = years[-2] if last is not None and last.month < 12 and len(years) > 1 else years[-1]
        year = c3.selectbox("Ano", years, index=years.index(default), key=f"{key}::ano")
        if last is not None and year == last.year and last.month < 12:
            st.warning(f"**{year} é parcial**: os dados vão até {last:%m/%Y}. Compare com cuidado com os outros "
                       "anos (o custo total parece menor só por ter menos meses).")
    cancer = c4.selectbox("Câncer", CANCER_OPTIONS, key=f"{key}::cancer")
    return {"view": view, "period": period, "year": year, "cancer": cancer}


def _no_window(repo):
    if not repo.has_window():
        st.info("Este processamento de impacto é anterior à janela da 1ª internação e ao Sankey. Refaça com "
                "`python main.py impact process` (a leitura do recebedor já feita é aproveitada).")
        return True
    return False


# ---- abas
def variability_tab(folder, version):
    repo = load_impact(folder, version)
    window_months = repo.manifest.get("janela_internacao", {}).get("meses", 12)
    variability_guide(window_months)
    f = filters(repo, "var")
    c1, c2 = st.columns([2, 1])
    splits = ["item"] if f["period"] == "window" else list(SPLITS)
    split = c1.radio("Separar internado e não internado por", splits, horizontal=True, key="var::separar",
                     format_func={"item": "o item (feito na internação ou fora)",
                                  "paciente": "o paciente (teve internação ou não)"}.get)
    min_providers = c2.number_input("Mín. de prestadores", 2, 100, 3, key="var::min",
                                    help="Só os procedimentos com pelo menos este nº de prestadores no geral.")
    tab = comparison(folder, version, f["period"], f["view"], f["cancer"], f["year"], split, int(min_providers))
    if tab.empty:
        st.info("Nenhum procedimento com esses filtros.")
        return
    a, b = SPLITS[split]
    ratio = f"razao_custo_{a}_{b}"
    m = st.columns(4)
    m[0].metric("Procedimentos comparados", thousands(tab["cod_prod_med"].nunique()))
    m[1].metric("CV mediano (geral)", br_number(tab["cv_entre_prestadores"].median(), 2) or "-")
    m[2].metric(f"CV mediano {CUT_LABEL[a]}", br_number(tab[f"cv_{a}"].median(), 2) or "-")
    m[3].metric(f"Razão mediana {CUT_LABEL[a]} ÷ {CUT_LABEL[b]}", br_number(tab[ratio].median(), 2) or "-")

    if f["period"] != "month":
        top = tab.head(15)
        long = pd.concat([top[["procedimento", col]].rename(columns={col: "custo"}).assign(recorte=label)
                          for col, label in (("custo_medio_paciente", "geral"),
                                             (f"custo_medio_paciente_{a}", CUT_LABEL[a]),
                                             (f"custo_medio_paciente_{b}", CUT_LABEL[b]))], ignore_index=True)
        long["procedimento"] = long["procedimento"].fillna("").str.slice(0, 45)
        fig = px.bar(long, x="custo", y="procedimento", color="recorte", barmode="group", orientation="h",
                     labels={"custo": "custo médio por paciente (R$)", "procedimento": ""},
                     title="Custo médio por paciente: geral x separado (os 15 procedimentos de maior custo total)")
        fig.update_layout(separators=PLOTLY_SEPARATORS, height=650, yaxis=dict(autorange="reversed"),
                          legend_title_text="")
        st.plotly_chart(fig, width="stretch")
    st.caption("Uma linha por procedimento" + (" e mês" if f["period"] == "month" else "") + ", do maior custo "
               "total para o menor. Colunas sem sufixo = o geral; com sufixo = cada lado da separação. Passe o "
               "mouse no cabeçalho para ver o que é cada coluna.")
    fmt = {**FORMATS, **{c: "reais" for c in tab if c.startswith("custo_medio_paciente_")},
           **{c: "inteiro" for c in tab if c.startswith(("n_pacientes_", "n_prestadores_"))},
           **{c: "decimal" for c in tab if c.startswith(("cv_", "razao_"))}}
    paged_table(tab, f"var::{f}::{split}::{min_providers}", columns, fmt, noun="procedimentos")


def providers_tab(folder, version):
    repo = load_impact(folder, version)
    providers_guide()
    f = filters(repo, "pp", periods=("year", "window"))
    c1, c2, c3 = st.columns([1, 1, 3])
    cuts = ["geral", "em_internacao", "fora_internacao"] + (
        [] if f["period"] == "window" else ["paciente_internado", "paciente_nao_internado"])
    cut = c1.selectbox("Recorte", cuts, format_func=CUT_LABEL.get, key="pp::recorte")
    min_providers = c2.number_input("Mín. de prestadores", 2, 100, 3, key="pp::min")
    opts = options(folder, version, f["period"], f["view"], f["cancer"], f["year"], int(min_providers))
    if not opts:
        st.info("Nenhum procedimento com esses filtros.")
        return
    cod = c3.selectbox("Procedimento (do maior custo total para o menor)", list(opts), format_func=opts.get,
                       key="pp::cod")
    tab = providers_of(folder, version, f["period"], f["view"], cod, f["cancer"], cut, f["year"])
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

    plot = tab.assign(prestador=tab["id_prestador"].astype(str) + " · " + tab["tipo_prestador"].fillna("?"))
    fig = px.scatter(plot, x="itens_por_paciente", y="custo_medio_item", size="n_pacientes", color="tipo_prestador",
                     hover_name="prestador",
                     hover_data={"custo_medio_paciente": ":.2f", "n_pacientes": True, "especialidade": True,
                                 "tipo_prestador": False},
                     labels={"itens_por_paciente": "itens por paciente (quantidade)",
                             "custo_medio_item": "custo médio por item, R$ (preço)", "tipo_prestador": "tipo",
                             "custo_medio_paciente": "custo médio por paciente", "n_pacientes": "pacientes"},
                     title=f"{opts[cod]} — cada ponto é um prestador")
    fig.add_vline(x=plot["itens_por_paciente"].median(), line_dash="dash", line_color="gray")
    fig.add_hline(y=plot["custo_medio_item"].median(), line_dash="dash", line_color="gray")
    fig.update_layout(separators=PLOTLY_SEPARATORS, height=550)
    st.plotly_chart(fig, width="stretch")
    st.caption("À direita: mais itens por paciente (quantidade). Mais alto: mais caro por item (preço). "
               "Tracejado: as medianas entre os prestadores. Tamanho: nº de pacientes.")
    paged_table(tab, f"pp::{f}::{cut}::{cod}", columns, FORMATS, noun="prestadores")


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
    st.markdown("**Mostrar só pacientes que tiveram...** — cada caixa é um período; com mais de um escolhido, "
                "o paciente precisa ter tido **todos**.")
    for col, (window, key) in zip(st.columns(len(boxes)), boxes.items()):
        col.multiselect(window, base.loc[base["janela"].astype(str) == window, "rotulo"].tolist(), key=key,
                        placeholder="todos")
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


TABS = {"Variabilidade entre prestadores": variability_tab, "Prestador × procedimento": providers_tab,
        "Internações": hospitalizations_tab, "Sankey de prestadores": sankey_tab}


def render(name, cost_folder, code_version):
    """Uma aba do impacto; se não houver processamento de impacto, diz como gerar."""
    folder = impact_folder(cost_folder)
    if not (folder / "manifesto.json").exists():
        st.info(f"Ainda não há processamento de impacto dos prestadores em `{folder}`. Gere com "
                "`python main.py impact process` (depois do cost) ou defina IMPACTOS_PASTA no .env.")
        return
    st.fragment(TABS[name])(str(folder), impact_version(folder, code_version))
