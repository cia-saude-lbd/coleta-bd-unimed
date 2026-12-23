"""Explorador de custo (Streamlit). Abrir com `python main.py cost app`.
Aba Introdução: como o custo é calculado, grupos, cuidados.
Seção PP1 (custo por câncer e paciente):
- Custo por câncer: custo de todos os pacientes de cada câncer, mês a mês ou ano a ano;
- Paciente: escolher um paciente; custo por mês ou ano, séries e procedimentos.
Seção PP2 (impacto dos prestadores; lê o processamento de impacto, IMPACTOS_PASTA): Internações,
Variabilidade entre prestadores, Prestador x procedimento e Sankey de prestadores.
Aba Grupos de procedimentos (fora das seções: serve às duas): mapa 2D dos códigos de procedimento pela
descrição (grupos do modelo e, embaixo, as categorias das regras), se `main.py cost embeddings` foi rodado.
Aba Medicamentos e materiais (fora das seções): o resultado da imputação do custo deles (`cost prices` e
`cost impute`): quanto ganhou custo, por tipo e ano, o que ficou FORA, os fracionados e o preço de cada código.
Aba Limpeza dos dados: o que foi descartado no processamento.

Tudo vem pronto de series/ (gravado no processamento); o app só lê. Cada aba é um fragment e
as leituras ficam em cache, renovado quando o processamento ou o código muda.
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
from trajectories.config.rules import GROUPS, in_group_order  # noqa: E402
from trajectories.domains.cost.interface.dictionary import columns, description  # noqa: E402
from trajectories.domains.cost.interface.intro import (MEASURE_HELP, cost_by_cancer_guide, intro,  # noqa: E402
                                               patient_guide)
from trajectories.core.interface.cards import metric_cards, thousands  # noqa: E402
from trajectories.core.interface.cleaning import cleaning_tab  # noqa: E402
from trajectories.core.interface.tables import paged_table, styled  # noqa: E402
from trajectories.core.formatting import br_number  # noqa: E402
from trajectories.domains.cost.query.cleaning import ProcedureCleaning  # noqa: E402
from trajectories.domains.cost.query.repository import PERIOD_LABEL, CostRepository, cost_by_cancer_figure  # noqa: E402
from trajectories.config.storage import BY_CANCER_PERIODS, PERIOD_COLUMN  # noqa: E402
from trajectories.domains.impact.interface import tabs as impact_tabs  # noqa: E402
from trajectories.domains.cost.interface import embeddings as embeddings_tab  # noqa: E402
from trajectories.domains.cost.interface import drug_prices as drug_prices_tab  # noqa: E402

st.set_page_config(page_title="Custo", layout="wide")
LIST_LIMIT = 1000          # a lista de seleção mostra só os N pacientes de maior custo
PERIODS = {label: period for period, label in PERIOD_LABEL.items()}      # "mês" -> "month"
CANCER_PERIODS = {PERIOD_LABEL[p]: p for p in BY_CANCER_PERIODS}        # por câncer: sem o diário
DATE_FORMAT = {"day": "%d/%m/%Y", "month": "%m/%Y"}
MEASURES = {"Custo total": "custo", "Custo oncológico": "custo_oncologico"}
SERIES_FORMATS = {"custo": "reais", "custo_oncologico": "reais", "n_procedimentos": "inteiro",
                  "n_sem_valor": "inteiro"}
GROUP_HELP = "\n\n".join(f"**{g}**: {t}" for g, t in GROUPS.items())


def reais(v):
    """1234.5 -> 'R$ 1.234,50'."""
    if v is None or pd.isna(v):
        return "-"
    return br_number(v, 2, "R$ ")


def _args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", default=os.getenv("CUSTOS_PASTA"))
    return ap.parse_known_args(sys.argv[1:])[0]


@st.cache_resource
def load_repo(folder, version):
    return CostRepository(folder)


def cache_version(folder):
    """Muda quando o processamento é refeito ou qualquer .py do pacote muda."""
    manifest = load_repo(folder, CODE_VERSION).layout.manifest
    return (manifest.stat().st_mtime if manifest.exists() else 0, CODE_VERSION)


@st.cache_data
def cost_by_cancer(folder, version, period):
    return load_repo(folder, version).cost_by_cancer(period)


@st.cache_data
def cancer_summary(folder, version):
    return load_repo(folder, version).cancer_summary()


@st.cache_data
def available_groups(folder, version):
    return in_group_order(load_repo(folder, version).patients()["grupo"].dropna().unique())


@st.cache_data(max_entries=32)
def patient_list(folder, version, group, cancer_type):
    """{id_pessoa: custo_total} dos LIST_LIMIT pacientes de maior custo do filtro."""
    pat = load_repo(folder, version).patients()
    m = pd.Series(True, index=pat.index) if group == "todos" else pat["grupo"].eq(group)
    if cancer_type != "todos":
        m &= pat[f"cancer_{cancer_type}"].fillna(False).astype(bool)
    top = (pat.loc[m, ["id_pessoa", "custo_total"]].fillna({"custo_total": 0})
           .nlargest(LIST_LIMIT, "custo_total", keep="first"))
    return dict(zip(top["id_pessoa"].astype(int), top["custo_total"].astype(float)))


@st.cache_resource(max_entries=32)
def load_trajectory(folder, version, pid):
    return load_repo(folder, version).trajectory(pid)


try:
    FOLDER = _args().pasta
    VERSION = cache_version(FOLDER)
    repo = load_repo(FOLDER, VERSION)
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()

man = repo.manifest
IMPUTED = repo.has_imputation          # medicamento e material com custo imputado (`cost impute`)
st.sidebar.caption(f"Processado em {man['gerado_em']} · regras {man['config']['assinatura']}")
if not IMPUTED:
    st.sidebar.caption("Medicamento e material **sem** custo imputado: rode `cost prices` e `cost impute`.")
st.sidebar.write(in_group_order(man["grupos"]))
if not repo.has_series:
    st.warning("Este processamento ainda não tem as séries de custo. Gere com "
               "`python main.py cost process --patients-only` (não relê a view requisitante).")
    st.stop()

# Seções: PP1 (custo por câncer e por paciente) e PP2 (impacto dos prestadores), cada uma com as suas abas;
# a Introdução, os Grupos de procedimentos (servem às duas) e a Limpeza dos dados ficam fora
EMBEDDINGS_TAB = "Grupos de procedimentos"     # o mapa 2D dos procedimentos
DRUG_PRICES_TAB = "Medicamentos e materiais"   # a imputação do custo deles
SECTIONS = {"pp1": "PP1 · Custo por câncer e paciente", "pp2": "PP2 · Impacto dos prestadores"}
tab_intro, tab_pp1, tab_pp2, tab_embeddings, tab_drug_prices, tab_cleaning = st.tabs(
    ["Introdução", SECTIONS["pp1"], SECTIONS["pp2"], EMBEDDINGS_TAB, DRUG_PRICES_TAB, "Limpeza dos dados"])
with tab_pp1:
    tab_cancer, tab_patient = st.tabs(["Custo por câncer", "Paciente"])
with tab_pp2:
    tab_impact = st.tabs(list(impact_tabs.TABS))

with tab_intro:
    intro(man, IMPUTED)


NO_VALUE_TEXT = ("Medicamento e material entram com o **custo imputado** (preço público × quantidade da executante; "
                 "aba Medicamentos e materiais); taxa e diária não têm valor nos dados e não entram no custo."
                 if IMPUTED else
                 "Material, medicamento, taxa e diária não têm valor nos dados e não entram no custo.")


@st.fragment
def by_cancer():
    cost_by_cancer_guide(man["config"], IMPUTED)
    c1, c2, c3 = st.columns([1, 1, 2])
    period_label = c1.radio("Agrupar por", list(CANCER_PERIODS), horizontal=True, key="cancer::periodo")
    period = CANCER_PERIODS[period_label]
    col = PERIOD_COLUMN[period]
    measure_label = c2.selectbox("Medida", list(MEASURES), key="cancer::medida",
                                 help="\n\n".join(f"**{k}**: {v}" for k, v in MEASURE_HELP.items()))
    measure = MEASURES[measure_label]
    tab = cost_by_cancer(FOLDER, VERSION, period)
    cancers = list(dict.fromkeys(tab["cancer"]))
    chosen = c3.multiselect("Câncer", cancers, default=cancers, key="cancer::tipos")
    tab = tab[tab["cancer"].isin(chosen)]
    if tab.empty:
        st.info("Nenhum custo para os cânceres escolhidos.")
        return
    st.plotly_chart(cost_by_cancer_figure(tab, period, measure), width="stretch")
    st.caption(f"**{measure_label}**: {MEASURE_HELP[measure_label]} Todo o custo dos pacientes de cada "
               "câncer (não só o do câncer), em qualquer data; quem tem dois tipos entra nas duas linhas e, "
               f"em **3 cânceres**, uma vez só. {NO_VALUE_TEXT} Mais detalhes no guia acima do gráfico.")

    st.subheader("No período inteiro")
    summary = cancer_summary(FOLDER, VERSION)
    summary = summary[summary["cancer"].isin(chosen)]
    fmt = {"pacientes": "inteiro", **SERIES_FORMATS}
    st.dataframe(styled(summary, fmt), hide_index=True, width="stretch", column_config=columns(
        summary, formats=fmt,
        pacientes="Nº de pacientes com o câncer (DRG ou CID), com ou sem procedimento"))

    st.subheader(f"Por {period_label}")
    wide = tab.pivot(index=col, columns="cancer", values=measure).reset_index()
    if period == "month":
        wide[col] = wide[col].dt.strftime("%m/%Y")
    fmt = {c: "reais" for c in wide.columns if c != col}
    st.dataframe(styled(wide, fmt), hide_index=True, width="stretch", column_config=columns(
        wide, formats=fmt,
        **{c: f"{measure_label} dos pacientes de {c} no {period_label}" for c in wide.columns if c != col}))


with tab_cancer:
    by_cancer()


def _card_value(label, v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "-"
    if label.startswith("Custo"):
        return reais(v)
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return f"{pd.Timestamp(v):%d/%m/%Y}"
    if isinstance(v, (int, np.integer)):
        return thousands(v)
    return str(v)


def choose_patient():
    """Filtros + lista dos pacientes de maior custo; a busca por id tem prioridade."""
    f1, f2, f3 = st.columns([1, 1, 2])
    groups = ["todos"] + available_groups(FOLDER, VERSION)
    group = f1.selectbox("Grupo", groups, index=groups.index("cancer_com_sentinela") if "cancer_com_sentinela" in groups else 0,
                         help=GROUP_HELP)
    cancer_type = f2.selectbox("Câncer", ["todos", *man["config"]["canceres_drg"]], key="tipo_paciente")
    search = f3.text_input("Buscar por id_pessoa", placeholder="ex.: 196573").strip()
    if search:
        if not search.isdigit():
            st.error("Digite só números.")
            return None
        return int(search)
    costs = patient_list(FOLDER, VERSION, group, cancer_type)
    if not costs:
        st.info("Nenhum paciente com esses filtros.")
        return None
    return st.selectbox(f"Paciente ({thousands(len(costs))} de maior custo do filtro)", list(costs),
                        format_func=lambda i: f"{i}  ·  {reais(costs[i])}")


def _year_of_days(t, where):
    """No diário, um ano por vez (~365 barras cabem na tela): 1º/jan a 31/dez do ano escolhido.
    Padrão: o ano da sentinela, senão o último com procedimento."""
    years = [int(y) for y in t.cost_series("year", complete=False)["ano"]]
    sent = t.sentinel
    year = sent.year if sent is not None and sent.year in years else years[-1]
    if len(years) > 1:
        year = where.select_slider("Ano", options=years, value=year, key=f"ano::{t.id_pessoa}")
    return pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)


def chart(t):
    patient_guide(IMPUTED)
    c1, c2 = st.columns([1, 3])
    period_label = c1.radio("Agrupar por", list(PERIODS), index=list(PERIODS).index("mês"), horizontal=True,
                            key=f"per::{t.id_pessoa}")
    period = PERIODS[period_label]
    if period == "day":
        start, end = _year_of_days(t, c2)
    else:
        periods = t.cost_series(period)[PERIOD_COLUMN[period]].tolist()
        start, end = periods[0], periods[-1]
        if len(periods) > 1:
            fmt = (lambda p: p.strftime(DATE_FORMAT[period])) if period in DATE_FORMAT else str
            start, end = c2.select_slider("Período", options=periods, value=(start, end), format_func=fmt,
                                          key=f"faixa::{t.id_pessoa}::{period}")
    st.plotly_chart(t.cost_figure(period, start, end), width="stretch")
    no_value = ("medicamento e material entram com o custo imputado; taxa e diária vêm sem valor" if IMPUTED
                else "material, medicamento, taxa e diária vêm sem valor")
    st.caption(("Cada barra é um dia do ano escolhido (dias sem procedimento = 0). " if period == "day" else "")
               + "Vermelho = custo oncológico (biópsia, anatomopatológico, consulta com oncologista, "
               f"radioterapia...); azul = demais. Só os itens com valor entram no custo ({no_value}); a dica de "
               "cada barra mostra quantos procedimentos houve e quantos tinham valor.")
    if IMPUTED:
        st.markdown("**Quanto é medicamento e material (custo imputado)**")
        st.plotly_chart(t.imputed_figure(period, start, end), width="stretch")
        st.caption("O mesmo custo do gráfico acima (mesma altura), separado em medicamento e material com custo "
                   "imputado (preço público × quantidade da executante) e o resto (cinza). Como foi imputado: aba "
                   "**Medicamentos e materiais**.")


PROCEDURE_COLUMNS = ["data", "rotulo", "categoria", "cod_prod_med", "procedimento", "tipo", "custo", "custo_tabela",
                     "custo_impu_med_mat", "qtd_executante", "oncologico", "tipo_atendimento",
                     "cid", "especialidade", "mes_relativo_sentinela"]
PROCEDURE_FORMATS = {**SERIES_FORMATS, "custo_tabela": "reais", "custo_impu_med_mat": "reais"}
YES_NO = {True: "sim", False: "não"}
REPEATS = {"primeiro_onco_data": "sentinela_data", "primeiro_onco_evento": "sentinela_evento"}
SUMMARIZED_IN_TYPE = ("cancer_pulmao", "cancer_prostata", "cancer_colorretal", "cancer_drg", "cancer_cid",
                      "drg_pulmao", "drg_prostata", "drg_colorretal")


def summary_fields(meta):
    m = meta.drop(["id_pessoa", *SUMMARIZED_IN_TYPE], errors="ignore")
    repeated = [c for c, same in REPEATS.items()
                if c in m and same in m and pd.notna(m[c]) and str(m[c]) == str(m[same])]
    return m.drop(repeated)


def _without_empty(df, hide):
    return df.dropna(axis=1, how="all") if hide else df


@st.fragment
def patient():
    pid = choose_patient()
    if pid is None:
        return
    t = load_trajectory(FOLDER, VERSION, pid)
    if t.meta.empty and t.items.empty:
        st.warning(f"Paciente {pid} não está no processamento.")
        return
    st.caption(t.summary())
    metric_cards(t.cards(), _card_value)        # o mesmo que repo.trajectory(id).cards()
    if t.items.empty:
        st.info("Paciente sem procedimentos no período processado.")
    else:
        st.subheader("Custo ao longo do tempo")
        chart(t)

    st.subheader("Ficha do paciente")
    hide = st.toggle("Esconder colunas vazias", value=True, key=f"vazias::{pid}")
    tabs = st.tabs(["Custo por dia", "Custo por mês", "Custo por ano", "Procedimentos", "Resumo"])
    plural = {"day": "dias", "month": "meses", "year": "anos"}
    for tab, period in zip(tabs[:3], ("day", "month", "year")):
        with tab:
            series = t.cost_series(period, complete=False)
            if series.empty:
                st.info("Sem procedimentos.")
                continue
            st.caption(f"{thousands(len(series))} {plural[period]} com procedimento (sem os períodos vazios)"
                       + (". É a base da previsão: o mensal é a soma destes dias." if period == "day" else ""))
            paged_table(series, f"{period}::{pid}", columns, SERIES_FORMATS, noun=plural[period])
    with tabs[3]:
        if t.items.empty:
            st.info("Sem procedimentos.")
        else:
            proc = t.relative_items()
            if "qtd_executante" in proc:                       # só medicamento e material: sim/não
                proc = proc.assign(qtd_executante=proc["qtd_executante"].astype("object").map(YES_NO))
            paged_table(_without_empty(proc[[c for c in PROCEDURE_COLUMNS if c in proc]], hide), f"proc::{pid}",
                       columns, PROCEDURE_FORMATS, noun="procedimentos")
    with tabs[4]:
        fields = summary_fields(t.meta)
        summary = pd.DataFrame({"campo": fields.index,
                                "valor": [None if pd.isna(v) else str(v) for v in fields],
                                "descrição": [description(c) for c in fields.index]})
        summary = summary.dropna(subset=["valor"]) if hide else summary
        st.dataframe(summary, hide_index=True, width="stretch", column_config=columns(summary))


with tab_patient:
    patient()

for _tab, _name in zip(tab_impact, impact_tabs.TABS):
    with _tab:
        impact_tabs.render(_name, FOLDER, CODE_VERSION)

with tab_embeddings:
    embeddings_tab.render(FOLDER, CODE_VERSION)

with tab_drug_prices:
    drug_prices_tab.render(FOLDER, CODE_VERSION)

with tab_cleaning:
    no_value = int(repo.quality().get("contagens", {}).get("procedimentos_sem_valor", 0))
    cleaning = ProcedureCleaning(repo.quality(), man)
    extra = [("Com valor na view", thousands(cleaning.final_rows - no_value),
              "procedimentos com valor na view requisitante. Os demais vêm com vlr_unid_proced = -1 (material, "
              f"medicamento, taxa, diária): {thousands(no_value)}")]
    if IMPUTED:
        imputed = repo.imputation_summary()
        extra.append(("Med/mat com custo imputado", thousands(imputed.get("linhas_com_custo_imputado", 0)),
                      f"dos {thousands(imputed.get('linhas_med_mat', 0))} medicamentos e materiais sem valor na view, "
                      "os que ganharam custo pelo preço público (aba Medicamentos e materiais). Também entram no "
                      "custo"))
    cleaning_tab(cleaning, man, columns,
                 final_help="linhas que viraram procedimento depois dos cortes abaixo (nada é colapsado: "
                            "cada cobrança conta)",
                 extra_metrics=extra)
