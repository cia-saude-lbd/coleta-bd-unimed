"""Abas do impacto dos prestadores (PP2) no app de custo, rodado sem tela com AppTest."""
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from trajectories.config.config import Config
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.impact.pipeline import ImpactPipeline

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "cost" / "interface" / "app.py")
IMPACT_TABS = ["Internações", "Variabilidade entre prestadores", "Sankey de prestadores", "Prestador × procedimento"]


@pytest.fixture
def folders(base_cost, tmp_path):
    CostPipeline(base_cost).run()
    cfg = Config("impact", views_base=base_cost.views_base, output=tmp_path / "saida_impacto",
                 hospitalization_window_months=1)
    ImpactPipeline(cfg, cost_output=base_cost.output).run()
    return base_cost.output, cfg.output


def _open(monkeypatch, cost, impact=None):
    monkeypatch.setenv("CUSTOS_PASTA", str(cost))
    if impact is None:
        monkeypatch.delenv("IMPACTOS_PASTA", raising=False)
    else:
        monkeypatch.setenv("IMPACTOS_PASTA", str(impact))
    at = AppTest.from_file(APP, default_timeout=90).run()
    assert not at.exception, at.exception
    return at


def test_impact_tabs(folders, monkeypatch):
    at = _open(monkeypatch, *folders)
    labels = [t.label for t in at.tabs]           # inclui as abas internas da aba Paciente
    assert labels[:4] == ["Introdução", "PP1 · Custo por câncer e paciente", "Custo por câncer", "Paciente"]
    pp2 = labels.index("PP2 · Impacto dos prestadores")                # as abas do impacto dentro da PP2
    assert labels[pp2 + 1:pp2 + 1 + len(IMPACT_TABS)] == IMPACT_TABS
    assert [l for l in labels if l in IMPACT_TABS] == IMPACT_TABS
    assert labels.index("Limpeza dos dados") > labels.index("Prestador × procedimento")
    # no topo das duas abas: a diferença entre elas (o mesmo filtro, perguntas diferentes)
    tops = [m.value for m in at.markdown if "Você está em:" in m.value]
    assert any("Você está em: Variabilidade entre prestadores" in t for t in tops)
    assert any("Você está em: Prestador × procedimento" in t for t in tops)
    assert all("Uma linha por" in t and "Como usar as duas" in t for t in tops)
    expanders = [e.label for e in at.expander]
    assert "Como usar e como ler a variabilidade entre prestadores" in expanders
    assert "Como ler: preço x quantidade" in expanders and "Como usar e como ler o Sankey dos prestadores" in expanders
    # variabilidade: 2020 é o último ano e vai até 02/2020 -> o padrão é 2019 (o último completo)
    year = next(s for s in at.selectbox if s.key == "var::ano")
    assert year.value == 2019
    for key in ("var::min", "pp::min"):                  # padrão 3; a glicose tem 2 prestadores
        next(n for n in at.number_input if n.key == key).set_value(2)
    at.run()
    next(n for n in at.number_input if n.key == "pp::min_pac").set_value(1).run()   # poucos pacientes no teste
    assert not at.exception, at.exception
    table = next(d.value for d in at.dataframe if "razao_na_fora_internacao" in d.value.columns)
    assert table["cod_prod_med"].tolist() == ["40302040"]           # glicose: 2 prestadores em 2019
    # a variabilidade em três tabelas, cada uma só com as suas colunas
    var = [d.value for d in at.dataframe if "procedimento" in d.value.columns and "cod_prod_med" in d.value.columns
           and any(c.startswith(("cv_", "razao_")) for c in d.value.columns)]
    assert len(var) == 3
    general, patient, inpatient = var
    assert "cv_entre_prestadores" in general and not any(c.endswith("internado") for c in general.columns)
    assert "razao_internado_nao_internado" in patient and not any("_internacao" in c for c in patient.columns)
    assert "razao_na_fora_internacao" in inpatient and "custo_medio_paciente_nao_internado" not in inpatient
    assert max(len(t.columns) for t in var) <= 15
    captions = [c.value for c in at.caption]                         # 2 gráficos: o paciente e os itens
    assert any("Compare **não internado**" in c for c in captions)
    assert any("mesmo** paciente internado" in c for c in captions)
    next(s for s in at.selectbox if s.key == "var::ano").set_value(2020).run()
    assert not at.exception, at.exception
    assert any("2020 é parcial" in w.value for w in at.warning)
    # prestador x procedimento: os 2 prestadores da glicose, com preço e quantidade
    providers = next(d.value for d in at.dataframe if "itens_por_paciente" in d.value.columns)
    assert set(providers["id_prestador"]) == {77, 99}
    assert providers["posicao"].tolist() == [1, 2]                      # os mais caros primeiro
    assert providers["custo_medio_paciente"].is_monotonic_decreasing
    # internações por câncer e o Sankey (paciente 1)
    summary = next(d.value for d in at.dataframe if "pct_internados" in d.value.columns)
    assert summary.set_index("cancer").loc["pulmao", "internados"] == 1
    assert any("1 pacientes" in m.value for m in at.markdown)


def test_impact_tabs_switch_view_and_window(folders, monkeypatch):
    at = _open(monkeypatch, *folders)
    period = next(s for s in at.selectbox if s.key == "var::periodo")
    period.set_value("1 meses após a 1ª internação").run()
    assert not at.exception, at.exception
    captions = [c.value for c in at.caption]                         # na janela todos são internados
    assert not any("Compare **não internado**" in c for c in captions)
    view = next(r for r in at.radio if r.key == "sk::visao")
    view.set_value("recebedor").run()
    assert not at.exception, at.exception
    node = next(s for s in at.selectbox if s.key == "sk::no")
    node.set_value("tipo_prestador").run()
    assert not at.exception, at.exception


def test_variability_one_month_at_a_time(folders, monkeypatch):
    """Mensal: a caixa "Mês" (mês/ano) fica no lugar do "Ano"; a variabilidade é entre prestadores dentro do
    mês escolhido, não entre meses."""
    at = _open(monkeypatch, *folders)
    next(s for s in at.selectbox if s.key == "var::periodo").set_value("mês").run()
    next(n for n in at.number_input if n.key == "var::min").set_value(2).run()
    assert not at.exception, at.exception
    assert not any(s.key == "var::ano" for s in at.selectbox)              # sem o ano: o mês já diz o ano
    month = next(s for s in at.selectbox if s.key == "var::mes")
    raw = [f"{o[3:]}-{o[:2]}" for o in month.options]                     # "01/2020" -> "2020-01"
    assert month.label == "Mês" and month.value == raw[-1]                # padrão: o último mês dos dados
    assert all(len(o) == 7 and o[2] == "/" for o in month.options)          # mostrado como mês/ano
    seen = 0
    for view in ("requisitante", "recebedor"):
        next(r for r in at.radio if r.key == "var::visao").set_value(view).run()
        options = next(s for s in at.selectbox if s.key == "var::mes").options
        for m in [f"{o[3:]}-{o[:2]}" for o in options]:   # cada mês: a tabela só tem aquele mês
            next(s for s in at.selectbox if s.key == "var::mes").set_value(m).run()
            assert not at.exception, at.exception
            tables = [d.value for d in at.dataframe if "razao_p90_p10" in d.value.columns]   # todos os pacientes
            assert all(pd.to_datetime(t["mes"]).dt.strftime("%Y-%m").eq(m).all() for t in tables)
            seen += bool(tables)
    assert seen, "nenhum mês com 2 prestadores no mesmo procedimento"


def test_providers_one_month_at_a_time(folders, monkeypatch):
    """Prestador x procedimento no mensal: os prestadores do procedimento comparados dentro de UM mês."""
    at = _open(monkeypatch, *folders)
    next(s for s in at.selectbox if s.key == "pp::periodo").set_value("mês").run()
    next(n for n in at.number_input if n.key == "pp::min").set_value(2).run()
    assert not at.exception, at.exception

    assert not any(s.key == "pp::ano" for s in at.selectbox)
    seen = 0
    for view in ("requisitante", "recebedor"):
        next(r for r in at.radio if r.key == "pp::visao").set_value(view).run()
        options = next(s for s in at.selectbox if s.key == "pp::mes").options
        for m in [f"{o[3:]}-{o[:2]}" for o in options]:   # cada mês: só os prestadores daquele mês
            next(s for s in at.selectbox if s.key == "pp::mes").set_value(m).run()
            assert not at.exception, at.exception
            if any(n.key == "pp::min_pac" for n in at.number_input):
                next(n for n in at.number_input if n.key == "pp::min_pac").set_value(1).run()   # poucos pacientes
            tables = [d.value for d in at.dataframe if "itens_por_paciente" in d.value.columns]
            assert all(pd.to_datetime(t["mes"]).dt.strftime("%Y-%m").eq(m).all() for t in tables)
            seen += bool(tables)
    assert seen, "nenhum mês com 2 prestadores no mesmo procedimento"


def test_cascading_cut_filters(folders, monkeypatch):
    """Prestador x procedimento: o filtro dos itens só se escolhe quando o paciente é "internado"."""
    at = _open(monkeypatch, *folders)
    assert any(s.key == "pp::itens_todos" and s.disabled for s in at.selectbox)       # paciente: todos
    patient = next(s for s in at.selectbox if s.key == "pp::paciente")
    patient.set_value("paciente_internado").run()
    assert not at.exception, at.exception
    items = next(s for s in at.selectbox if s.key == "pp::itens")
    assert items.options == ["todos os itens", "feitos na internação", "feitos fora da internação"]
    items.set_value("internado_na_internacao").run()
    assert not at.exception, at.exception
    patient = next(s for s in at.selectbox if s.key == "pp::paciente")
    patient.set_value("paciente_nao_internado").run()
    assert not at.exception, at.exception
    assert not any(s.key == "pp::itens" for s in at.selectbox)


def test_without_impact_processing(folders, monkeypatch):
    """Sem o processamento de impacto, as abas dizem como gerar e o resto do app funciona."""
    cost, _ = folders
    at = _open(monkeypatch, cost)            # sem IMPACTOS_PASTA e sem "impactos" ao lado de custos
    assert any("impact process" in i.value for i in at.info)


def test_impact_folder_next_to_the_cost_one(folders, monkeypatch):
    """Sem IMPACTOS_PASTA, o app procura a pasta "impactos" ao lado da de custos."""
    import shutil
    cost, impact = folders
    shutil.copytree(impact, cost.parent / "impactos")
    at = _open(monkeypatch, cost)
    assert not any("impact process" in i.value for i in at.info)
