"""Explorador de trajetórias (Streamlit). Abrir com `python main.py clinical app`.
Aba Introdução: como ler o app, como o câncer é identificado, os 4 grupos, cuidados.
Aba Sankey: uma caixa de filtro por período antes da sentinela (o mais próximo primeiro).
Aba Paciente: escolher um paciente; gráfico de eventos e tabela paginada.
Aba Limpeza dos dados: o que foi descartado, colapsado ou removido no processamento.

Desempenho: cada aba é um fragment (um clique reexecuta só a própria aba) e tudo que lê disco
ou varre a base fica em cache, renovado quando o processamento ou o código muda.
Tudo que o usuário vê fica em português."""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

PACKAGE = Path(__file__).resolve().parents[3]                   # src/processing/trajectories
sys.path.insert(0, str(PACKAGE.parent))


def code_version():
    return max(p.stat().st_mtime for p in PACKAGE.rglob("*.py"))


# O Streamlit só recarrega este arquivo: se outro .py do pacote mudou com o app aberto,
# descarta os módulos antigos para importar os novos.
CODE_VERSION = code_version()
if getattr(sys.modules.get("trajectories"), "_version", CODE_VERSION) != CODE_VERSION:
    for _m in [m for m in sys.modules if m == "trajectories" or m.startswith("trajectories.")]:
        del sys.modules[_m]
import trajectories  # noqa: E402
trajectories._version = CODE_VERSION
from trajectories.domains.clinical.interface.dictionary import columns, description  # noqa: E402
from trajectories.domains.clinical.interface.intro import GROUP_HELP, groups_note, intro, sankey_guide  # noqa: E402
from trajectories.domains.clinical.query.cleaning import EventCleaning  # noqa: E402
from trajectories.domains.clinical.query.sankey import (DEFAULT_WINDOWS, SENTINEL, SankeyAnalysis,  # noqa: E402
                                                sankey_presence)
from trajectories.config.config import Config  # noqa: E402
from trajectories.config.rules import in_group_order  # noqa: E402
from trajectories.config.storage import FORMAT_VERSION  # noqa: E402
from trajectories.core.interface.cleaning import cleaning_tab  # noqa: E402
from trajectories.core.query.repository import Trajectory, TrajectoryRepository  # noqa: E402

st.set_page_config(page_title="Trajetórias", layout="wide")
LIST_LIMIT = 1000          # a lista de seleção mostra só os N pacientes mais ativos


def _args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", default=os.getenv("TRAJETORIAS_PASTA"))
    return ap.parse_known_args(sys.argv[1:])[0]


def cache_version(folder):
    """Muda quando o processamento é refeito ou qualquer .py do pacote muda: o cache não devolve
    objetos criados com a classe antiga."""
    manifest = (Path(folder) if folder else Config().output) / "manifesto.json"
    return (manifest.stat().st_mtime if manifest.exists() else 0, CODE_VERSION)


@st.cache_resource
def load_repo(folder, version):
    return TrajectoryRepository(folder)


@st.cache_resource(show_spinner="Preparando a base do Sankey (só na 1ª vez após cada processamento)...")
def load_presence(folder, version):
    return sankey_presence(load_repo(folder, version))


@st.cache_data
def sankey_labels(folder, version):
    return sorted(load_presence(folder, version)["rotulo"].dropna().unique())


@st.cache_resource(max_entries=8)
def load_analysis(folder, cancer_type, ignore, version):
    repo = load_repo(folder, version)
    pat = repo.patients()
    cohort = pat[pat["id_pessoa"].isin(repo.cohort("cancer_com_sentinela", cancer_type or None))]
    return SankeyAnalysis.from_presence(load_presence(folder, version), cohort, DEFAULT_WINDOWS, ignore)


@st.cache_data
def available_groups(folder, version):
    return in_group_order(load_repo(folder, version).patients()["grupo"].dropna().unique())


@st.cache_data(max_entries=32)
def patient_list(folder, version, group, cancer_type):
    """{id_pessoa: n_eventos} dos LIST_LIMIT pacientes mais ativos do filtro."""
    pat = load_repo(folder, version).patients()
    m = pd.Series(True, index=pat.index) if group == "todos" else pat["grupo"].eq(group)
    if cancer_type != "todos":
        m &= pat[f"cancer_{cancer_type}"].fillna(False).astype(bool)
    top = pat.loc[m, ["id_pessoa", "n_eventos"]].nlargest(LIST_LIMIT, "n_eventos", keep="first")
    return dict(zip(top["id_pessoa"].astype(int), top["n_eventos"].astype(int)))


@st.cache_resource(max_entries=32)
def load_trajectory(folder, version, pid):
    return load_repo(folder, version).trajectory(pid)


@st.cache_data(max_entries=128)
def load_detail(folder, version, table, pid):
    return load_repo(folder, version).detail(table, pid)


try:
    FOLDER = _args().pasta
    VERSION = cache_version(FOLDER)
    repo = load_repo(FOLDER, VERSION)
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()

man = repo.manifest
st.sidebar.caption(f"Processado em {man['gerado_em']} · regras {man['config']['assinatura']}")
st.sidebar.write(in_group_order(man["grupos"]))
OLD_FORMAT = man["config"].get("versao_formato") != FORMAT_VERSION
OLD_FORMAT_WARNING = ("Este processamento foi feito numa versão anterior do formato: as tabelas de comorbidades "
                      "e programas não estão disponíveis. Atualize com `python main.py clinical process "
                      "--patients-only` (refaz só pacientes e detalhes, sem reprocessar os eventos).")
if OLD_FORMAT:
    st.warning(OLD_FORMAT_WARNING)

tab_intro, tab_sankey, tab_patient, tab_cleaning = st.tabs(
    ["Introdução", "Sankey", "Paciente", "Limpeza dos dados"])

with tab_intro:
    intro(man)

PERIODS = {name: f"{-end} a {-start} meses antes" for name, start, end in DEFAULT_WINDOWS}


ALL = "todos"


def clear(sentinel_key, period_keys):
    st.session_state[sentinel_key] = ALL
    for k in period_keys:
        st.session_state[k] = []


@st.fragment
def sankey():
    sankey_guide()
    c1, c2, c3 = st.columns([1, 1, 2])
    cancer_type = c1.selectbox("Câncer", ["", "pulmao", "prostata", "colorretal"],
                               format_func=lambda x: x or "todos")
    top_k = c2.slider("Eventos por janela", 3, 15, 8)
    all_labels = sankey_labels(FOLDER, VERSION) if man["grupos"].get("cancer_com_sentinela") else []
    ignore = tuple(c3.multiselect(
        "Esconder eventos do Sankey", all_labels, default=[],
        placeholder="nenhum (ex.: outros: servico complementar, hemograma)",
        help="Tira estes eventos do gráfico, das tabelas e dos filtros de período, como se o paciente "
             "não os tivesse feito. Útil para eventos muito comuns (exames de rotina, \"outros: ...\") "
             "que aparecem como mais frequentes em todo período e escondem o resto. "
             "Ao esconder ou mostrar eventos, os filtros de período são zerados."))

    analysis = load_analysis(FOLDER, cancer_type, ignore, VERSION)
    if not analysis.base:
        st.warning("Nenhum paciente com sentinela nesta coorte "
                   "(precisa de DRG de câncer + evento oncológico). Veja a aba Paciente.")
        return

    # Uma caixa por janela (a mais próxima da sentinela primeiro) + uma para o evento sentinela.
    prefix = f"filtro::{cancer_type}::{ignore}"
    sentinel_key = f"{prefix}::{SENTINEL}"
    boxes = {w: f"{prefix}::{w}" for w in analysis.nearest_windows}
    chosen_sentinel = st.session_state.get(sentinel_key, ALL)
    filters = ([(SENTINEL, chosen_sentinel)] if chosen_sentinel != ALL else []) + \
        [(w, r) for w, k in boxes.items() for r in st.session_state.get(k, [])]
    n = len(analysis.patients(filters))
    base = analysis.ranking([], top=None)

    st.markdown("**Mostrar só pacientes que tiveram...** — cada caixa é um período antes do sentinela. "
                "Com mais de um evento escolhido, o paciente precisa ter tido **todos**. "
                "Os eventos estão do mais para o menos frequente; quantos pacientes do filtro atual "
                "tiveram cada um está na tabela abaixo do gráfico.")
    # O navegador guarda a seleção pelo TEXTO da opção: ele não pode mudar de um filtro para outro
    # (ex.: contagens no texto), senão a seleção anterior se perde. Opções fixas = base.
    cols = st.columns(len(boxes) + 1)
    # cada paciente tem um único evento sentinela: escolha única
    cols[0].selectbox("Evento sentinela", [ALL] + analysis.sentinels().index.tolist(), key=sentinel_key)
    for col, (window, key) in zip(cols[1:], boxes.items()):
        options = base.loc[base["janela"].astype(str) == window, "rotulo"].tolist()
        col.multiselect(PERIODS[window], options, key=key, placeholder=ALL)

    head = st.columns([4, 1])
    head[0].markdown(f"**{n:,} pacientes** no filtro — "
                     + (" · ".join(f"`{PERIODS.get(w, 'sentinela')}: {r}`" for w, r in filters)
                        or "base completa"))
    head[1].button("Limpar filtros", disabled=not filters, on_click=clear, args=(sentinel_key, list(boxes.values())))

    st.caption(
        "Cada coluna é um período antes do sentinela; o paciente aparece pelo evento que ele mais teve "
        "naquele período. **sem evento**: nenhum atendimento no período (ou só eventos escondidos). "
        f"**demais eventos**: teve atendimento, mas o evento principal não está entre os {top_k} mais "
        "comuns do período (aumente \"Eventos por janela\" para ver mais). Não confundir com os eventos "
        "\"outros: ...\" (ex.: outros: servico complementar), que são itens que nenhuma regra classificou.")
    st.plotly_chart(analysis.figure(filters, top_k), width="stretch")

    st.subheader("Eventos mais frequentes por período")
    st.caption("Uma tabela por período, do mais próximo do sentinela ao mais distante, "
               "com os pacientes do filtro atual.")
    rk = analysis.ranking(filters, top=top_k)
    for col, window in zip(st.columns(len(analysis.nearest_windows)), analysis.nearest_windows):
        tab = rk.loc[rk["janela"].astype(str) == window, ["rotulo", "pacientes", "pct"]]
        col.markdown(f"**{PERIODS[window]}**")
        if tab.empty:
            col.caption("Nenhum evento neste período.")
            continue
        col.dataframe(tab, hide_index=True, width="stretch", column_config=columns(
            tab, formats={"pacientes": "localized", "pct": "%.1f%%"},
            pacientes=f"Nº de pacientes do filtro que tiveram o evento de {PERIODS[window]}",
            pct="% dos pacientes do filtro atual"))


with tab_sankey:
    sankey()


def _date(v):
    return "-" if v is None or pd.isna(v) else f"{pd.Timestamp(v):%d/%m/%Y}"


def _card_value(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "-"
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return _date(v)
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    return str(v)


def choose_patient():
    """Filtros + lista dos pacientes mais ativos; a busca por id tem prioridade."""
    groups_note(man.get("grupos", {}))
    f1, f2, f3 = st.columns([1, 1, 2])
    groups = ["todos"] + available_groups(FOLDER, VERSION)
    group = f1.selectbox("Grupo", groups, index=groups.index("cancer_com_sentinela") if "cancer_com_sentinela" in groups else 0,
                         help=GROUP_HELP)
    cancer_type = f2.selectbox("Câncer", ["todos", "pulmao", "prostata", "colorretal"], key="tipo_paciente")
    search = f3.text_input("Buscar por id_pessoa", placeholder="ex.: 196573").strip()
    if search:
        if not search.isdigit():
            st.error("Digite só números.")
            return None
        return int(search)
    n_ev = patient_list(FOLDER, VERSION, group, cancer_type)
    if not n_ev:
        st.info("Nenhum paciente com esses filtros.")
        return None
    return st.selectbox(f"Paciente ({len(n_ev):,} mais ativos do filtro)", list(n_ev),
                        format_func=lambda i: f"{i}  ·  {n_ev[i]:,} eventos")


def chart(t):
    patient_labels = t.items["rotulo"].value_counts().index.tolist()
    c1, c2, c3 = st.columns([2, 1, 2])
    labels = c1.multiselect("Linhas (rótulos)", patient_labels, default=patient_labels[:5],
                            key=f"rot::{t.id_pessoa}")
    auto = t.auto_granularity()
    options = list(t.GRANULARITIES)
    gran = c2.selectbox("Agrupar por", options, index=options.index(auto), key=f"gran::{t.id_pessoa}",
                        format_func=Trajectory.GRANULARITY_LABELS.get)
    periods = list(t.series(gran, labels=[]).index)
    start, end = periods[0], periods[-1]
    if len(periods) > 1:
        fmt = Trajectory.TICK_FORMATS[gran]
        start, end = c3.select_slider("Período", options=periods, value=(start, end),
                                      format_func=lambda p: f"{p:{fmt}}", key=f"per::{t.id_pessoa}::{gran}")

    # Comorbidades (uma tabela do paciente, como pessoa ou drg) logo abaixo, no mesmo eixo de tempo.
    com = load_detail(FOLDER, VERSION, "comorbidades", t.id_pessoa)
    com = com.dropna(subset=["data"]) if "data" in com else com.iloc[0:0]
    if OLD_FORMAT or com.empty:
        st.plotly_chart(t.line_figure(gran, labels, start=start, end=end), width="stretch")
        # formato antigo: não dá para saber se há comorbidades; não dizer "sem comorbidades"
        st.caption("Comorbidades indisponíveis neste processamento (formato antigo)." if OLD_FORMAT
                   else "Sem comorbidades registradas para este paciente.")
        return
    whole = start == periods[0] and end == periods[-1]          # período inteiro: mostra todas as comorbidades
    st.plotly_chart(t.figure_with_comorbidities(com, gran, labels, start=start, end=end, expand=whole),
                    width="stretch")
    outside = 0 if whole else int(((com["data"] < start) | (com["data"] > t.period_end(end, gran))).sum())
    st.caption(f"Comorbidades: {len(com):,} registro(s) de {com['comorbidade'].nunique():,} comorbidade(s)"
               + (f" · {outside} fora do período escolhido" if outside else "")
               + ". Losango azul-turquesa = registrada antes do sentinela; magenta vazado = depois. "
                 "A faixa vermelha clara marca os 24 meses antes do sentinela.")


MAIN_COLUMNS = ["data", "rotulo", "procedimento", "especialidade", "oncologico",
                "mes_relativo_sentinela"]
DETAIL_TITLES = {"pessoa": "Cadastro (pessoa)", "endereco": "Endereços", "drg": "Internações (DRG)"}
PATIENT_TABS = ["Eventos", "Comorbidades", "Resumo"] + list(DETAIL_TITLES.values())


def comorbidities_tab(t, hide):
    """Duas tabelas do paciente: comorbidades (com o mês relativo à sentinela) e programas de cuidado."""
    if OLD_FORMAT:
        st.warning(OLD_FORMAT_WARNING)
        return
    comorb = load_detail(FOLDER, VERSION, "comorbidades", t.id_pessoa).drop(columns="id_pessoa", errors="ignore")
    programs = load_detail(FOLDER, VERSION, "programas", t.id_pessoa).drop(columns="id_pessoa", errors="ignore")
    if "comorbidade" not in comorb:                       # sem registro (ou processamento antigo)
        comorb = pd.DataFrame(columns=["data", "comorbidade", "classificacao"])
    comorb = t.relative(comorb)
    st.markdown(f"**Comorbidades** — {len(comorb):,} registro(s) de {comorb['comorbidade'].nunique():,} "
                "comorbidade(s), em ordem de data")
    if comorb.empty:
        st.caption("Nenhuma comorbidade registrada.")
    else:
        tab = _without_empty(comorb, hide)
        st.dataframe(tab, hide_index=True, width="stretch", column_config=columns(
            tab, data="Data do evento clínico que registrou a comorbidade (dat_evento)"))
    st.markdown(f"**Programas de cuidado** — {len(programs):,} programa(s) em que o paciente está "
                "(linhas de cuidado e produtos; não são comorbidades)")
    if programs.empty:
        st.caption("Nenhum programa de cuidado.")
    else:
        tab = _without_empty(programs, hide)
        st.dataframe(tab, hide_index=True, width="stretch", column_config=columns(
            tab, data="Data do programa (atendimento, entrada ou marcação), quando informada"))


# Campos que repetem outro: a sentinela É o 1º evento oncológico de quem tem câncer, e
# tipo_cancer já resume os cancer_<tipo>.
REPEATS = {"primeiro_onco_data": "sentinela_data", "primeiro_onco_evento": "sentinela_evento"}
SUMMARIZED_IN_TYPE = ("cancer_pulmao", "cancer_prostata", "cancer_colorretal", "cancer_drg", "cancer_cid",
                      "drg_pulmao", "drg_prostata", "drg_colorretal")      # tipo_cancer + fonte_cancer


def summary_fields(meta):
    """Linha do paciente sem id_pessoa e sem campos que repetem o valor de outro."""
    m = meta.drop(["id_pessoa", *SUMMARIZED_IN_TYPE], errors="ignore")
    repeated = [c for c, same in REPEATS.items()
                if c in m and same in m and pd.notna(m[c]) and str(m[c]) == str(m[same])]
    return m.drop(repeated)


def _without_empty(df, hide):
    return df.dropna(axis=1, how="all") if hide else df


def paged_table(t, hide):
    # colunas vazias são avaliadas no paciente inteiro, para não mudarem entre páginas
    ev = _without_empty(t.relative_items()[MAIN_COLUMNS], hide)
    c1, c2, c3 = st.columns([1, 1, 3])
    size = c1.selectbox("Linhas por página", [10, 25, 50, 100], key=f"tam::{t.id_pessoa}")
    n_pages = max(1, -(-len(ev) // size))
    page = c2.number_input("Página", min_value=1, max_value=n_pages, value=1, step=1,
                           key=f"pag::{t.id_pessoa}::{size}")
    first = (page - 1) * size
    c3.caption(f"Eventos {first + 1:,}–{min(first + size, len(ev)):,} de {len(ev):,} · página {page} de {n_pages}")
    rows = ev.iloc[first:first + size]
    st.dataframe(rows, hide_index=True, width="stretch", column_config=columns(rows))


@st.fragment
def patient():
    pid = choose_patient()
    if pid is not None:
        t = load_trajectory(FOLDER, VERSION, pid)
        if t.meta.empty and t.items.empty:
            st.warning(f"Paciente {pid} não está no processamento.")
        else:
            st.caption(t.summary())
            m = t.meta
            cards = t.cards()                           # o mesmo que repo.trajectory(id).cards()
            for col, (label, value) in zip(st.columns(len(cards)), cards.items()):
                col.metric(label, _card_value(value))

            if t.items.empty:
                st.info("Paciente sem eventos no período processado.")
            else:
                st.subheader("Trajetória")
                chart(t)

            st.subheader("Ficha do paciente")
            hide = st.toggle("Esconder colunas vazias", value=True, key=f"vazias::{pid}")
            tabs = st.tabs(PATIENT_TABS)
            with tabs[0]:
                if t.items.empty:
                    st.info("Sem eventos.")
                else:
                    paged_table(t, hide)
            with tabs[1]:
                comorbidities_tab(t, hide)
            with tabs[2]:
                fields = summary_fields(m)
                summary = pd.DataFrame({"campo": fields.index,
                                        "valor": [None if pd.isna(v) else str(v) for v in fields],
                                        "descrição": [description(c) for c in fields.index]})
                summary = summary.dropna(subset=["valor"]) if hide else summary
                st.dataframe(summary, hide_index=True, width="stretch", column_config=columns(summary))
            for tab, table in zip(tabs[3:], DETAIL_TITLES):
                with tab:
                    # o paciente já foi escolhido acima: id_pessoa não precisa aparecer
                    det = load_detail(FOLDER, VERSION, table, pid).drop(columns="id_pessoa", errors="ignore")
                    if det.empty:
                        st.info(f"Sem registros em `{table}` para este paciente.")
                    else:
                        st.caption(f"{len(det):,} linha(s) · {det.shape[1]} colunas")
                        det = _without_empty(det, hide)
                        st.dataframe(det, hide_index=True, width="stretch", column_config=columns(det))

with tab_patient:
    patient()

with tab_cleaning:
    cleaning_tab(EventCleaning(repo.quality(), man), man, columns,
                 final_help="linhas que viraram evento depois de todos os cortes abaixo")
