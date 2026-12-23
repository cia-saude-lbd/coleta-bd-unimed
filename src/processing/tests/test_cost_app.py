"""App de custo (Streamlit), rodado sem tela com AppTest. Os textos de UI verificados estão em português."""
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from conftest import sample_imputation_inputs
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.repository import CostRepository

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "cost" / "interface" / "app.py")


@pytest.fixture
def cost(base_cost):
    CostPipeline(base_cost).run()
    return CostRepository(base_cost.output)


@pytest.fixture
def imputed(cost, base_cost):
    """O mesmo processamento, com o custo de medicamento e material imputado (a imputação de exemplo)."""
    items = cost.patient_items(2)
    sample_imputation_inputs(base_cost, int(items.loc[items["tipo"] == "MEDICAMENTO", "id_solic"].iloc[0]))
    CostPipeline(base_cost).write_imputation()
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
    assert labels[-2:] == ["Medicamentos e materiais", "Limpeza dos dados"]          # fora das seções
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
    drug_tab = next(t for t in at.tabs if t.label == "Medicamentos e materiais")
    imputation_texts = {m.value for m in drug_tab.markdown}        # a aba da imputação explica a executante
    text = " ".join(m.value for m in at.markdown if m.value not in imputation_texts)
    assert "| **Custo oncológico** |" in text and "por paciente atendido" not in text
    assert "`BIOPSIA`" in text and "`QT ORAL`" in text                          # a regra real
    # o custo vem do requisitante; a executante só dá a quantidade de medicamento e material (imputação)
    assert "executante" not in (text.replace("view executante sem CID", "").replace("quantidade da executante", "")
                                .replace("linhas da executante", "").replace("`cost impute`", ""))
    assert "O custo oncológico está subestimado" in text                       # sem imputação: o aviso antigo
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
    assert _metric(at, "Com valor na view") == "17"                       # 19 finais - 2 sem valor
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


def test_cost_app_without_imputation(cost, monkeypatch):
    """Sem `cost impute`: a aba diz como gerar, e o paciente não ganha o gráfico do imputado."""
    at = _open(cost, monkeypatch)
    assert any("cost impute" in i.value for i in at.info)
    assert not any(m.label == "Com custo imputado" for m in at.metric)
    assert _metric(at, "Custo med/mat imputado (R$)") == "-"


def test_cost_app_shows_imputation(imputed, monkeypatch):
    """Com `cost impute`: os números da imputação, o aviso do que ficou FORA, o gráfico por ano, os textos e,
    no paciente, o custo imputado (card, gráfico e colunas dos procedimentos)."""
    at = _open(imputed, monkeypatch)
    assert _metric(at, "Linhas de med/mat") == "2" and _metric(at, "Com custo imputado") == "2 (100%)"
    assert _metric(at, "Quantidade da executante") == "1 (50%)"
    assert _metric(at, "Med/mat com custo imputado") == "2"                       # aba Limpeza dos dados
    fora = next(w.value for w in at.warning if "FORA" in w.value)
    assert "1 linhas da executante sem solicitação" in fora and "R$ 10,00" in fora
    by_type = next(d.value for d in at.dataframe if {"tipo", "pct_com_custo_imputado"} <= set(d.value.columns)
                   and "ano" not in d.value.columns and "qtd_executante" not in d.value.columns)
    assert by_type.set_index("tipo").loc["MEDICAMENTO", "custo_impu_corrigido"] == 200
    origin = next(d.value for d in at.dataframe if "qtd_executante" in d.value.columns and "linhas" in d.value.columns)
    assert set(origin["qtd_executante"]) == {"sim", "não"}
    prices = next(d.value for d in at.dataframe if "preco_tabela" in d.value.columns)
    assert len(prices) == 3
    text = " ".join(m.value for m in at.markdown)
    assert "têm custo imputado" in text and "O custo oncológico está subestimado" not in text

    at.text_input[0].set_value("2").run()                                        # a carboplatina (R$ 200)
    assert not at.exception, at.exception
    assert _metric(at, "Custo med/mat imputado (R$)") == "R$ 200,00"
    assert any(c.value.startswith("O mesmo custo do gráfico acima") for c in at.caption)
    proc = next(d.value for d in at.dataframe if {"cod_prod_med", "tipo", "tipo_atendimento"} <= set(d.value.columns))
    carbo = proc.set_index("cod_prod_med").loc["90000001"]
    assert carbo["custo_impu_med_mat"] == 200 and carbo["qtd_executante"] == "sim"
