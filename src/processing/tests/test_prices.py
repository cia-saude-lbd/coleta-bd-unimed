"""Preços públicos de medicamentos e materiais (main.py cost prices): o texto, a embalagem da CMED e a
ligação de cada código a um preço. As fontes aqui são pequenas e inventadas: nada é baixado."""
import pandas as pd
import pytest

from trajectories.domains.cost.build.drug_prices.matching import DrugPriceMatcher
from trajectories.domains.cost.build.drug_prices.parsing import doses, normalize, package, route, substance_key, unit_measure, unit_price


def test_normalize_decimal_and_thousands():
    assert normalize("Cloreto de sódio 0,9%") == "CLORETO DE SODIO 0.9%"
    assert normalize("1.000 MG COM REV") == "1000 MG COM REV"


def test_doses_are_comparable():
    assert doses("MEROPENEM 1G SOL INJ FA") == {"1000MG"}
    assert doses("LEVOTIROXINA 25MCG VO COMP") == {"0.025MG"}
    assert doses("DIPIRONA 500MG/ML SOL INJ") == {"500MG/ML"}
    assert doses("AMOXICILINA 250MG/5ML SUSP OR") == {"50MG/ML"}


@pytest.mark.parametrize("unimed, cmed", [
    ("QUETIAPINA", "HEMIFUMARATO DE QUETIAPINA"),
    ("ENALAPRIL", "MALEATO DE ENALAPRIL"),
    ("DIPIRONA", "DIPIRONA MONOIDRATADA"),
    ("CLORETO DE SODIO", "CLORETO DE SÓDIO"),
    ("PIPERACILINA + TAZOBACTAM", "PIPERACILINA SÓDICA;TAZOBACTAM SÓDICO"),
    ("MEROPENEM", "MEROPENÉM TRI-HIDRATADO"),
    ("AGUA BIDESTILADA", "ÁGUA PARA INJEÇÃO"),
])
def test_same_substance_key(unimed, cmed):
    assert substance_key(normalize(unimed)) == substance_key(normalize(cmed))


def test_mineral_salts_stay_apart():
    assert substance_key("CLORETO DE MAGNESIO") != substance_key("SULFATO DE MAGNESIO")


def test_route():
    assert route("QUETIAPINA 25MG VO COMP") == route("25 MG COM REV CT BL AL X 30") == "oral_solido"
    assert route("DIPIRONA 500MG/ML SOL INJ AMP 2ML") == "injetavel"
    assert route("SIMETICONA 75MG/ML VO FR ( CADA 1 GOTA )") == "oral_liquido"


@pytest.mark.parametrize("apresentacao, expected", [
    ("500 MG/ML SOL INJ CT 120 AMP VD AMB X 2 ML(EMB HOSP)", (120, 2, "ML")),
    ("100 MG COM CT BL AL PLAS PVDC TRANS X 30", (30, None, None)),
    ("20 MG COM CT 2 BL AL PLAS X 15", (30, None, None)),
    ("250 MG PO LIOF INJ CT FA + SER DESC", (1, None, None)),
    ("20 MG/G POM DERM CT BG AL X 15 G", (1, 15, "G")),
])
def test_package(apresentacao, expected):
    assert package(apresentacao) == expected


def test_unit_measure():
    assert unit_measure(normalize("IPRATROPIO 0,25MG/ML NASAL FR ( CADA 1 GOTA )")) == ("GOTA", 1.0)
    assert unit_measure(normalize("LUVA NAO ESTERIL M ( CADA 2 UNIDADES )")) == ("UNIDADE", 2.0)
    assert unit_measure(normalize("GAZE 7 5X7 5CM (PACOTE COM 10 UNIDADES)")) == ("UNIDADE", 10.0)
    assert unit_measure(normalize("DIETA 1,5 KCAL/ML ( CADA 1 MILILITRO )")) == ("ML", 1.0)
    assert unit_measure(normalize("DIPIRONA 500MG/ML SOL INJ AMP 2ML")) == ("UNIDADE", 1.0)


def test_unit_price():
    box = "500 MG/ML SOL INJ CT 100 AMP X 2 ML"
    assert unit_price(200.0, box, "UNIDADE", 1, 2) == pytest.approx(2.0)          # 1 ampola
    assert unit_price(200.0, box, "UNIDADE", 1, 4) == pytest.approx(4.0)          # ampola de 4 mL: o preço do mL
    assert unit_price(200.0, box, "ML", 1) == pytest.approx(1.0)
    assert unit_price(200.0, box, "GOTA", 1) == pytest.approx(0.05)               # 20 gotas = 1 mL
    assert unit_price(100.0, "100 UI/ML SOL INJ CT FA X 10 ML", "UI", 1) == pytest.approx(0.1)
    assert unit_price(30.0, "25 MG COM CT BL X 30", "ML", 1) is None              # sem volume: não converte


@pytest.fixture
def matcher():
    cmed = pd.DataFrame({
        "registro": ["1", "2", "3"],
        "substancia": ["DIPIRONA MONOIDRATADA", "DIPIRONA SÓDICA", "HEMIFUMARATO DE QUETIAPINA"],
        "produto": ["A", "B", "C"],
        "apresentacao": ["500 MG/ML SOL INJ CT 100 AMP X 2 ML", "500 MG/ML SOL INJ CT 50 AMP X 2 ML",
                         "25 MG COM REV CT BL AL X 30"],
        "laboratorio": ["L"] * 3, "restricao_hospitalar": [False] * 3,
        "preco_pf": [200.0, 150.0, 30.0], "preco_pmc": [None, None, 40.0], "mes_preco": "2025-06",
    })
    tuss = pd.DataFrame({"codigo": ["90000001", "90508610"],
                         "termo": ["DIPIRONA SÓDICA", "SULFATO DE NEOMICINA + BACITRACINA ZÍNCICA"],
                         "apresentacao": ["500 MG/ML SOL INJ CT 50 AMP X 2 ML", "POM DERM"],
                         "registro": ["2", "9"]})
    bps = pd.DataFrame({
        "codigo_catmat": ["10", "11", "12"],
        "descricao": ["SERINGA, MATERIAL:POLIPROPILENO, CAPACIDADE:10 ML, AGULHA:SEM AGULHA",
                      "SERINGA, MATERIAL:POLIPROPILENO, CAPACIDADE:5 ML, AGULHA:SEM AGULHA",
                      "SERINGA, MATERIAL:POLIPROPILENO, CAPACIDADE:10 ML, AGULHA:SEM AGULHA"],
        "unidade": ["UNIDADE", "UNIDADE", "CAIXA"], "preco_unitario": [0.5, 0.3, 50.0],
        "mes_preco": ["2024-01", "2024-01", "2024-01"],
    })
    return DrugPriceMatcher({"cmed": cmed, "tuss20": tuss, "bps": bps}, "ipca", "2015-01")


def _codes(*rows):
    return pd.DataFrame(rows, columns=["cod_prod_med", "procedimento", "tipo", "n_itens"])


def test_match(matcher):
    out = matcher.match(_codes(
        ("90000001", "DIPIRONA SODICA 500 MG/ML SOL INJ CT 50 AMP X 2 ML", "MEDICAMENTO", 5),
        ("91129168", "DIPIRONA 500MG/ML SOL INJ AMP 2ML", "MEDICAMENTO", 4),
        ("91128145", "QUETIAPINA 25MG VO COMP", "MEDICAMENTO", 3),
        ("90508610", "SERINGA DESCARTAVEL 10 ML SEM AGULHA", "MATERIAL", 2),
        ("91100461", "INIBIDOR DE BOMBA DE PROTON (H+) 40MG VO COMP", "MEDICAMENTO", 1),
    )).set_index("cod_prod_med")
    assert out.loc["90000001", "fonte"] == "cmed_registro"
    assert out.loc["90000001", "preco_unitario"] == pytest.approx(3.0)            # 150 / 50 ampolas
    assert out.loc["91129168", "fonte"] == "cmed_nome"
    assert out.loc["91129168", "preco_unitario"] == pytest.approx(2.5)            # mediana de 2 e 3
    assert out.loc["91128145", "preco_unitario"] == pytest.approx(1.0)
    # o código 90508610 é da TUSS 20 (neomicina), mas aqui é uma seringa: vale a descrição, não o código
    assert out.loc["90508610", "fonte"] == "bps"
    assert out.loc["90508610", "preco_unitario"] == pytest.approx(0.5)            # a CAIXA não entra
    assert pd.isna(out.loc["91100461", "fonte"])
    assert out.loc["91100461", "motivo_sem_preco"] == "substancia_nao_achada_na_cmed"
    # o preço de tabela é o do mês-base: menor que o de jun/2025
    assert out.loc["90000001", "preco_tabela"] < out.loc["90000001", "preco_unitario"]
