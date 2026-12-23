"""Imputação do custo de medicamento e material (`main.py cost impute`): preço público × quantidade da
executante, ligada ao requisitante pela solicitação + código. Sem ligação, 1 unidade; a executante sem
solicitação fica fora (só contada)."""
import json

import pandas as pd
import pytest

from conftest import _exec, _write
from trajectories.domains.cost.build.drug_prices.imputation import content, fractional_codes, impute
from trajectories.domains.cost.build.inflation import add_inflation, inflation_table
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.repository import CostRepository

NO_INFLATION = inflation_table(None, "2015-01")


def _items(rows):
    cols = ["id_pessoa", "data", "id_solic", "cod_prod_med", "tipo", "custo"]
    d = pd.DataFrame(rows, columns=cols)
    return d.astype({"id_solic": "Int64", "cod_prod_med": "string", "tipo": "string",
                     "data": "datetime64[ns]", "custo": "float64"})


def _prices(rows):
    p = pd.DataFrame(rows, columns=["cod_prod_med", "tipo", "preco_tabela"])
    return p.astype({"cod_prod_med": "string", "tipo": "string"}).set_index(["cod_prod_med", "tipo"])["preco_tabela"]


def _quantities(rows):
    q = pd.DataFrame(rows, columns=["id_solic", "cod_prod_med", "tipo", "qtd", "n_linhas"])
    return q.astype({"id_solic": "Int64", "cod_prod_med": "string", "tipo": "string"})


def test_impute_rules():
    items = _items([
        (1, "2020-01-10", 10, "900", "MEDICAMENTO", None),     # 2 linhas do mesmo item: 6 unidades divididas
        (1, "2020-01-10", 10, "900", "MEDICAMENTO", None),
        (1, "2020-01-11", None, "900", "MEDICAMENTO", None),   # sem solicitação: 1 unidade
        (2, "2020-02-01", 20, "700", "MATERIAL", None),        # estorno total: quantidade líquida 0
        (2, "2020-02-01", 21, "701", "MATERIAL", None),        # liga, mas o código não tem preço
        (2, "2020-02-02", 22, "900", "MEDICAMENTO", None),     # tem solicitação, mas não está na executante
        (2, "2020-02-03", 23, "101", "CONSULTA", 113.04),      # outro tipo: não mexe
        (2, "2020-02-04", 24, "902", "MEDICAMENTO", 7.0),      # já tem valor na view: não imputa
    ])
    prices = _prices([("900", "MEDICAMENTO", 2.0), ("700", "MATERIAL", 5.0), ("902", "MEDICAMENTO", 1.0)])
    quantities = _quantities([(10, "900", "MEDICAMENTO", 6.0, 3), (20, "700", "MATERIAL", 0.0, 2),
                              (21, "701", "MATERIAL", 4.0, 1), (24, "902", "MEDICAMENTO", 9.0, 1)])
    out = impute(items, prices, quantities)
    assert out["custo_impu_med_mat"].iloc[:6].fillna(-1).tolist() == [6.0, 6.0, 2.0, 0.0, -1, 2.0]   # -1 = vazio
    assert out["qtd_executante"].tolist()[:6] == [True, True, False, True, True, False]
    assert pd.isna(out.loc[6, "custo_impu_med_mat"]) and pd.isna(out.loc[6, "qtd_executante"])
    assert pd.isna(out.loc[7, "custo_impu_med_mat"]) and pd.isna(out.loc[7, "qtd_executante"])

    # o custo soma as duas parcelas; vazio só quando as duas estão vazias
    corrected = add_inflation(out, NO_INFLATION)
    assert list(corrected.columns[corrected.columns.get_loc("custo"):][:4]) == [
        "custo", "custo_tabela", "custo_impu_med_mat", "qtd_executante"]
    assert corrected["custo"].tolist()[:4] == [6.0, 6.0, 2.0, 0.0]
    assert pd.isna(corrected.loc[4, "custo"]) and corrected.loc[6, "custo"] == 113.04
    assert corrected.loc[7, "custo"] == 7.0
    assert corrected["custo_tabela"].isna().sum() == 6                     # o valor da view não muda


def test_fractional_codes_count_one_unit():
    """Frasco/bisnaga cobrado em fração (mL, gota, UI, g) na executante: a quantidade é ignorada e conta 1.
    O soro de 100 mL (mediana 2 por linha) continua pela quantidade; o "(CADA 1 MILILITRO)" já tem preço
    por mL; a ampola de 2 mL não tem conteúdo que se fracione."""
    assert content("AMINOVEN 10% 100 MG/ML SOL INJ CT FR VD INC X 500 ML") == "500 ML"
    assert content("NOVOLIN R 100 UI/ML SOL INJ CT 1 FA VD INC X 10 ML") == "UI"
    assert content("NISTATINA + OXIDO DE ZINCO 100.000 UI/G + 200 MG/G POM DERM CT BG AL X 60G") == "UI"
    assert content("FIBRINASE POM DERM CT BG AL X 30 G") == "30 G"
    assert content("DIPIRONA 500MG/ML SOL INJ AMP 2ML") is None
    assert content("BROMETO DE ROCURONIO 10 MG/ML SOL INJ IV CT 12 FA VD INC X 5 ML") == "5 ML"
    assert content("POMADA X 5 G") is None
    assert content("MEROPENEM 1 G PO P/ SOL INJ FA") is None                      # 1 G é a dose
    assert content("IPRATROPIO 20MCG/DOSE NASAL FR ( CADA 1 DOSE )") == "CADA DOSE"
    assert content("LUVA DE PROCEDIMENTO NAO ESTERIL M ( CADA 2 UNIDADES )") is None

    table = pd.DataFrame({
        "cod_prod_med": ["1", "2", "3", "4", "5", "6", "7"],
        "tipo": ["MEDICAMENTO"] * 7,
        "procedimento": ["AMINOVEN 10% SOL INJ FR X 500 ML", "CLORETO DE SODIO 9MG/ML SOL INJ FR 100ML",
                         "DIETA 1,5 KCAL/ML ( CADA 1 MILILITRO )", "DIPIRONA 500MG/ML SOL INJ AMP 2ML",
                         "LACTULONA XPE FR X 120 ML", "INSUNORM R 100 UI/ML SOL INJ FA X 10 ML",
                         "IPRATROPIO 20MCG/DOSE NASAL FR ( CADA 1 DOSE )"],
        "medida": ["1 UNIDADE", "1 UNIDADE", "1 ML", "1 UNIDADE", "1 UNIDADE", "1 UNIDADE", "1 UNIDADE"],
        "preco_tabela": [99.0, 4.0, 0.05, 1.8, 26.0, 32.0, 17.0],
    }).astype({"cod_prod_med": "string", "tipo": "string"})
    per_code = pd.DataFrame({"cod_prod_med": ["1", "2", "3", "4", "5", "6", "7"], "tipo": ["MEDICAMENTO"] * 7,
                             "n_linhas": [10, 10, 10, 10, 10, 10, 10], "n_linhas_qtd_alta": [9, 1, 10, 6, 4, 1, 8]})
    frac = fractional_codes(table, per_code)
    # lactulona: só 4 de 10 linhas com >= 5; insulina (UI): sempre, mesmo com a mediana baixa
    assert sorted(frac["cod_prod_med"]) == ["1", "6", "7"]

    items = _items([(1, "2020-01-10", 10, "1", "MEDICAMENTO", None), (1, "2020-01-10", 11, "2", "MEDICAMENTO", None)])
    quantities = _quantities([(10, "1", "MEDICAMENTO", 500.0, 1), (11, "2", "MEDICAMENTO", 2.0, 1)])
    out = impute(items, _prices([("1", "MEDICAMENTO", 99.0), ("2", "MEDICAMENTO", 4.0)]), quantities, frac)
    assert out["custo_impu_med_mat"].tolist() == [99.0, 8.0]       # não 500 × 99
    assert out["qtd_executante"].tolist() == [False, True]


def test_add_inflation_creates_empty_imputation_columns():
    items = _items([(1, "2020-01-10", 10, "101", "CONSULTA", 100.0)])
    ipca = inflation_table("ipca", "2015-01")
    out = add_inflation(items, ipca)
    assert pd.isna(out.loc[0, "custo_impu_med_mat"]) and pd.isna(out.loc[0, "qtd_executante"])
    assert str(out["qtd_executante"].dtype) == "boolean"
    factor = ipca.set_index("mes").loc["2020-01-01", "fator"]
    assert out.loc[0, "custo"] == pytest.approx(100 * factor)


def test_cost_impute(base_cost):
    """Ponta a ponta: process -> tabela de preços -> executante -> impute. Carboplatina (paciente 2) liga
    com 3 linhas na executante (2 + 1 - 1 de estorno = 2 unidades); a seringa (paciente 1) não acha a
    executante e conta 1; uma linha de material sem solicitação fica fora; um medicamento só na executante
    também fica fora. Rodar de novo dá o mesmo resultado."""
    CostPipeline(base_cost).run()
    before = CostRepository(base_cost.output)
    p1, p2 = before.patient_items(1), before.patient_items(2)
    syringe = p1[p1["tipo"] == "MATERIAL"].iloc[0]
    carbo = p2[p2["tipo"] == "MEDICAMENTO"].iloc[0]
    assert pd.isna(syringe["custo"]) and pd.isna(carbo["custo"])
    total_before = before.patients().set_index("id_pessoa")["custo_total"]

    views = base_cost.views_base
    request = int(carbo["id_solic"])
    executante = [
        _exec(2, "2020-01-20", "90000001", "CARBOPLATINA 450MG", "MEDICAMENTO", qty=2, value=-1, request=request),
        _exec(2, "2020-01-21", "90000001", "CARBOPLATINA 450MG", "MEDICAMENTO", qty=1, value=-1, request=request),
        _exec(2, "2020-01-22", "90000001", "CARBOPLATINA 450MG", "MEDICAMENTO", qty=-1, value=-1, request=request,
              record="CE"),                                                                 # estorno
        _exec(1, "2020-01-10", "70000001", "SERINGA DESCARTAVEL 10 ML", "MATERIAL", qty=4, value=-1,
              request=-1),                                                                  # sem solicitação
        _exec(2, "2020-01-20", "90000002", "FILGRASTIM 300MCG", "MEDICAMENTO", qty=3, value=-1,
              request=987654),                                                              # só na executante
    ]
    for f in (views / "executante" / "competencia_mes=2020-01").iterdir():
        f.unlink()
    _write(pd.DataFrame(executante), views / "executante" / "competencia_mes=2020-01")
    prices = base_cost.output / "precos_publicos"
    prices.mkdir(parents=True)
    pd.DataFrame({"cod_prod_med": ["90000001", "70000001", "90000002"],
                  "tipo": ["MEDICAMENTO", "MATERIAL", "MEDICAMENTO"],
                  "procedimento": ["CARBOPLATINA (QUIMIOTERAPIA)", "SERINGA DESCARTAVEL 10 ML", "FILGRASTIM 300MCG"],
                  "medida": ["1 UNIDADE"] * 3,
                  "preco_tabela": [100.0, 2.5, 50.0]}).to_parquet(prices / "precos_por_codigo.parquet", index=False)

    summary = CostPipeline(base_cost).write_imputation()
    cost = CostRepository(base_cost.output)
    carbo = cost.patient_items(2).set_index("cod_prod_med").loc["90000001"]
    assert carbo["custo_impu_med_mat"] == 200 and bool(carbo["qtd_executante"]) and carbo["custo"] == 200
    assert pd.isna(carbo["custo_tabela"])
    syringe = cost.patient_items(1).set_index("cod_prod_med").loc["70000001"]
    assert syringe["custo_impu_med_mat"] == 2.5 and not bool(syringe["qtd_executante"])
    other = cost.patient_items(1)
    assert other.loc[other["tipo"] != "MATERIAL", "qtd_executante"].isna().all()

    patients = cost.patients().set_index("id_pessoa")
    assert patients.loc[2, "custo_total"] == pytest.approx(total_before[2] + 200)
    assert patients.loc[1, "custo_total"] == pytest.approx(total_before[1] + 2.5)
    assert patients.loc[1, "n_sem_valor"] == 0
    month = cost.series("month", 2).set_index("mes")
    assert month["custo"].sum() == pytest.approx(patients.loc[2, "custo_total"])

    assert summary["linhas_med_mat"] == 2 and summary["linhas_com_custo_imputado"] == 2
    assert summary["linhas_qtd_executante"] == 1
    assert summary["linhas_fracionadas_contadas_1"] == 0 and summary["codigos_fracionados"] == 0
    assert summary["fora_executante_sem_solicitacao"] == {"linhas": 1, "custo_corrigido_que_teria": 10.0}
    full = json.loads((base_cost.output / "imputacao" / "manifesto.json").read_text(encoding="utf-8"))
    assert full["so_executante_com_solicitacao"] == [
        {"tipo": "MEDICAMENTO", "itens": 1, "linhas": 1, "qtd": 3.0, "custo_tabela_que_teria": 150.0}]
    assert full["executante"]["executante_quantidade_negativa"] == 1
    assert cost.manifest["imputacao_med_mat"]["linhas_com_custo_imputado"] == 2

    # de novo (retoma: os meses da executante já estão prontos) e depois a inflação: o mesmo custo
    CostPipeline(base_cost).write_imputation()
    CostPipeline(base_cost).write_inflation()
    again = CostRepository(base_cost.output).patient_items(2).set_index("cod_prod_med").loc["90000001"]
    assert again["custo"] == 200 and again["custo_impu_med_mat"] == 200


def test_impute_needs_the_price_table(base_cost):
    CostPipeline(base_cost).run()
    with pytest.raises(RuntimeError, match="cost prices"):
        CostPipeline(base_cost).write_imputation()
