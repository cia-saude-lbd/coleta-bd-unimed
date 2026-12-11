"""App de custo (Streamlit), rodado sem tela com AppTest. Os textos de UI verificados estão em português."""
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.repository import CostRepository

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "cost" / "interface" / "app.py")


@pytest.fixture
def cost(base_cost):
    CostPipeline(base_cost).run()
    return CostRepository(base_cost.output)


def _open(cost, monkeypatch):
    monkeypatch.setenv("CUSTOS_PASTA", str(cost.folder))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _metric(at, label):
    return next(m.value for m in at.metric if m.label == label)


def test_cost_app_tabs_and_cost_by_cancer(cost, monkeypatch):
    at = _open(cost, monkeypatch)
    labels = [t.label for t in at.tabs]           # as abas internas do paciente ficam dentro de "Paciente"
    assert labels[:4] == ["Introdução", "PP1 · Custo por câncer e paciente", "Custo por câncer", "Paciente"]
    assert labels.index("PP2 · Impacto dos prestadores") > labels.index("Paciente")    # seções: PP1, PP2
    assert labels[-1] == "Limpeza dos dados"                                         # fora das seções
    assert "Sankey" not in labels
    assert len(at.get("plotly_chart")) >= 2                     # custo por câncer + paciente
    summary = next(d.value for d in at.dataframe if "pacientes" in d.value.columns and "cancer" in d.value.columns)
    assert summary.set_index("cancer").loc["pulmao", "pacientes"] == 3
    year = next(r for r in at.radio if r.key == "cancer::periodo")
    year.set_value("ano").run()
    assert not at.exception, at.exception
    wide = next(d.value for d in at.dataframe if "ano" in d.value.columns)
    assert wide["ano"].tolist() == [2019, 2020]


def test_cost_app_explains_each_measure(cost, monkeypatch):
    at = _open(cost, monkeypatch)
    assert any(e.label == "Como usar e como ler o gráfico de custo por câncer" for e in at.expander)
    assert any(e.label == "Como ler o custo do paciente" for e in at.expander)
    text = " ".join(m.value for m in at.markdown)
    assert "| **Custo oncológico** |" in text and "por paciente atendido" not in text
    assert "`BIOPSIA`" in text and "`QT ORAL`" in text                          # a regra real
    assert "executante" not in text.replace("view executante sem CID", "")      # custo vem do requisitante
    measure = next(s for s in at.selectbox if s.label == "Medida")
    assert "Custo oncológico" in measure.help


def test_cost_app_patient(cost, monkeypatch):
    at = _open(cost, monkeypatch)
    # padrão: grupo "cancer_com_sentinela", o paciente de maior custo (id 1, R$ 50)
    assert _metric(at, "Custo total (R$)") == "R$ 50,00"
    assert _metric(at, "Procedimentos") == "6" and _metric(at, "Com valor") == "5 (83%)"
    assert {"Custo por dia", "Custo por mês", "Custo por ano", "Procedimentos", "Resumo"} <= {t.label for t in at.tabs}
    assert next(r for r in at.radio if r.key == "cancer::periodo").options == ["mês", "ano"]   # por câncer: sem dia
    per = next(r for r in at.radio if r.key == "per::1")
    assert per.options == ["dia", "mês", "ano"] and per.value == "mês"
    per.set_value("dia").run()
    assert not at.exception, at.exception
    year = next(s for s in at.select_slider if s.label == "Ano")                       # um ano por vez
    assert [int(y) for y in year.options] == [2019, 2020]
    year.set_value(2019).run()
    assert not at.exception, at.exception
    assert any("dia" in d.value.columns for d in at.dataframe)                          # aba Custo por dia
    at.text_input[0].set_value("2").run()
    assert not at.exception, at.exception
    assert _metric(at, "Custo total (R$)") == "R$ 20,00"


def test_cost_app_cleaning(cost, monkeypatch):
    at = _open(cost, monkeypatch)
    # a mesma aba do clínico: métricas, cascata, dimensões, grupos
    assert _metric(at, "Linhas lidas (requisitante)") == "23" and _metric(at, "Procedimentos finais") == "19"
    assert "17" in [m.value for m in at.metric if m.label == "Com valor"]  # 19 finais - 2 sem valor
    assert any(s.value == "Do requisitante aos procedimentos" for s in at.subheader)
    assert any("pessoa" in d.value.columns for d in at.dataframe)                      # dimensões
    groups = next(d.value for d in at.dataframe if "critério" in d.value.columns)
    assert groups["grupo"].tolist() == ["cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"]
    group = next(s for s in at.selectbox if s.label == "Grupo")
    assert group.options == ["todos", "cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"]


def test_cost_app_asks_for_series_when_missing(cost, monkeypatch):
    shutil.rmtree(cost.folder / "series")
    at = _open(cost, monkeypatch)
    assert any("cost process --patients-only" in w.value for w in at.warning)


def test_cost_app_tables_sort_and_filter_every_row(cost, monkeypatch):
    """Paginada, mas "Ordenar por" e o filtro valem para a tabela inteira (antes de cortar a página)."""
    at = _open(cost, monkeypatch)

    def procedures():
        return next(d.value for d in at.dataframe if {"cod_prod_med", "tipo", "tipo_atendimento"} <= set(d.value.columns))

    every = procedures()
    assert len(every) == 6
    next(s for s in at.selectbox if s.key == "ord::proc::1").set_value("custo").run()
    next(s for s in at.selectbox if s.key == "ordem::proc::1").set_value("decrescente").run()
    assert not at.exception, at.exception
    costs = procedures()["custo"]
    assert costs.iloc[0] == every["custo"].max() and costs.isna().iloc[-1]     # sem valor vai para o fim
    next(s for s in at.selectbox if s.key == "fcol::proc::1").set_value("tipo").run()
    next(t for t in at.text_input if t.key == "ftxt::proc::1").set_value("material").run()
    assert not at.exception, at.exception
    assert procedures()["tipo"].str.contains("MATERIAL", case=False).all()
    assert any("(de 6 no total)" in c.value for c in at.caption)
