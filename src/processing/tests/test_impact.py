"""Impacto dos prestadores (PP2): procedimentos do custo -> internações (todos os pacientes) e prestador x
procedimento x período, só dos pacientes com câncer, em recortes (geral, internação)."""
import json

import numpy as np
import pandas as pd
import pytest

from trajectories.config.config import Config
from trajectories.domains.cost.build.series import ALL_CANCERS
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.impact.build.providers import ProviderReducer
from trajectories.domains.impact.pipeline import ImpactPipeline
from trajectories.domains.impact.query.analysis import (ProviderSankey, cut_comparison, hospitalization_summary,
                                                        eligible_providers, fixed_price, price_quantity_figure,
                                                        quantity_bars,
                                                        procedure_options,
                                                        procedure_providers, provider_presence)
from trajectories.domains.impact.query.repository import ImpactRepository

GLUCOSE, BIOPSY = "40302040", "40601110"


@pytest.fixture
def impact(base_cost, tmp_path):
    CostPipeline(base_cost).run()
    cfg = Config("impact", views_base=base_cost.views_base, output=tmp_path / "saida_impacto")
    ImpactPipeline(cfg, cost_output=base_cost.output).run()
    return ImpactRepository(cfg.output)


def test_hospitalizations_of_every_patient(impact):
    h = impact.hospitalizations().set_index(["id_pessoa", "n_internacao"])
    # paciente 3 (sem câncer): 05/10 a 08/10 (1 dia sem item no meio continua a mesma) e 01/11
    first = h.loc[(3, 1)]
    assert (first["inicio"], first["fim"]) == (pd.Timestamp("2019-10-05"), pd.Timestamp("2019-10-08"))
    assert first["dias"] == 4 and first["dias_com_item"] == 3 and first["n_itens"] == 4 and first["custo"] == 40
    assert h.loc[(3, 2), "inicio"] == pd.Timestamp("2019-11-01") and h.loc[(3, 2), "dias"] == 1
    # paciente 1 (pulmão): a biópsia, cobrada duas vezes
    assert h.loc[(1, 1), "n_itens"] == 2 and h.loc[(1, 1), "custo"] == 20
    assert len(h) == 3


def test_patients_have_the_first_hospitalization_as_sentinel(impact):
    p = impact.patients().set_index("id_pessoa")
    assert bool(p.loc[3, "paciente_internado"]) and p.loc[3, "n_internacoes"] == 2
    assert p.loc[3, "primeira_internacao"] == pd.Timestamp("2019-10-05") and p.loc[3, "dias_internado"] == 5
    assert not p.loc[4, "paciente_internado"] and pd.isna(p.loc[4, "primeira_internacao"])
    assert set(p.index) >= {1, 2, 3, 4, 5}                      # todos os pacientes, com ou sem câncer
    q = impact.quality()["contagens"]
    assert q["internacoes"] == 3 and q["pacientes_internados"] == 2


def test_provider_procedure_only_cancer_patients(impact):
    pp = impact.provider_procedure("year", cod=GLUCOSE).set_index("id_prestador")
    # glicose em 2019: paciente 2 (pulmão, prestador 99) e 4 (colorretal, prestador 77); o 3 não tem câncer
    assert set(pp.index) == {77, 99}
    assert (pp["n_pacientes"] == 1).all() and (pp["custo_medio_paciente"] == 10).all()
    assert pp["desvio_padrao_paciente"].isna().all()            # 1 paciente: sem desvio
    assert impact.provider_procedure("year", cancer="colorretal", cod=GLUCOSE)["id_prestador"].tolist() == [77]
    assert set(impact.manifest["config"]["canceres"]) == {"pulmao", "prostata", "colorretal", ALL_CANCERS}


def test_variability_between_providers(impact):
    v = impact.variability("year").set_index("cod_prod_med").loc[GLUCOSE]
    assert v["n_prestadores"] == 2 and v["n_pacientes"] == 2 and v["custo_total"] == 20
    assert v["media_entre_prestadores"] == 10 and v["cv_entre_prestadores"] == 0 and v["razao_p90_p10"] == 1


def test_hospitalization_cuts(impact):
    """Dois filtros em cascata: o paciente (não internado, internado) e, só do internado, o item."""
    assert impact.manifest["config"]["recortes"] == ["geral", "paciente_nao_internado", "paciente_internado",
                                                     "internado_na_internacao", "internado_fora_internacao"]
    month = pd.Timestamp("2020-01-01")
    inside = impact.provider_procedure("month", cut="internado_na_internacao", cod=BIOPSY)
    assert inside["mes"].tolist() == [month] and inside["n_itens"].tolist() == [2]
    assert inside["custo_total"].tolist() == [20]
    assert impact.provider_procedure("month", cut="internado_fora_internacao", cod=BIOPSY).empty
    assert len(impact.provider_procedure("month", cut="paciente_internado", cod=BIOPSY)) == 1
    assert impact.provider_procedure("month", cut="paciente_nao_internado", cod=BIOPSY).empty
    # fora da internação = o ambulatório de quem JÁ FOI internado: a tomografia de dez/2019 do paciente 1 entra;
    # a glicose dos pacientes 2 e 4 (nunca internados) não entra, só em "não internado"
    TOMOGRAPHY = "41001060"
    out = impact.provider_procedure("year", cut="internado_fora_internacao", cod=TOMOGRAPHY)
    assert out["id_prestador"].tolist() == [99] and out["custo_total"].tolist() == [10]
    assert impact.provider_procedure("year", cut="internado_fora_internacao", cod=GLUCOSE).empty
    assert set(impact.provider_procedure("year", cut="paciente_nao_internado", cod=GLUCOSE)["id_prestador"]) == {77, 99}


def test_items_without_provider_are_counted(impact):
    q = impact.quality()["contagens"]
    assert q["requisitante_itens_sem_prestador"] == 1 and q["requisitante_custo_sem_prestador_reais"] == 10
    prov = impact.providers().set_index("id_prestador")
    assert prov.loc[77, "n_pacientes"] == 1 and prov.loc[77, "n_procedimentos"] == 1
    assert prov.loc[77, "especialidade"] == "GENERICA"           # a mais frequente do prestador
    codes = impact.procedures().set_index("cod_prod_med")
    assert codes.loc[BIOPSY, "n_descricoes"] == 2                 # biópsia pulmonar e de pele: mesmo código
    assert q["codigos_com_mais_de_uma_descricao"] >= 1


def test_mean_and_deviation_add_up_across_buckets():
    """Os buckets somam n, soma e soma dos quadrados: a média e o desvio são os exatos."""
    keys = dict(cancer=ALL_CANCERS, recorte="geral", id_prestador=1, cod_prod_med="X", ano=2020)
    a = pd.DataFrame([{**keys, "n_pacientes": 2, "soma": 30.0, "soma2": 500.0, "n_itens": 2}])    # 10 e 20
    b = pd.DataFrame([{**keys, "n_pacientes": 1, "soma": 30.0, "soma2": 900.0, "n_itens": 3}])    # 30
    row = ProviderReducer("requisitante").provider_procedure([a, b], "year").iloc[0]
    assert row["n_pacientes"] == 3 and row["custo_medio_paciente"] == 20
    assert np.isclose(row["desvio_padrao_paciente"], np.std([10, 20, 30], ddof=1))
    # preço x quantidade: 60 / 5 itens = 12 por item; 5 itens / 3 pacientes; 12 x 5/3 = 20 por paciente
    assert row["custo_medio_item"] == 12 and np.isclose(row["itens_por_paciente"], 5 / 3)


@pytest.fixture
def impact_window(base_cost, tmp_path):
    """Janela de 1 mês a partir da 1ª internação (os dados vão até 2020-02-29: o fim da última competência)."""
    CostPipeline(base_cost).run()
    cfg = Config("impact", views_base=base_cost.views_base, output=tmp_path / "saida_impacto",
                 hospitalization_window_months=1)
    ImpactPipeline(cfg, cost_output=base_cost.output).run()
    return ImpactRepository(cfg.output)


def test_window_after_first_hospitalization(impact_window):
    r = impact_window
    p = r.patients().set_index("id_pessoa")
    # paciente 3: janela 2019-10-05 a 2019-11-04: a 1ª internação (4 itens) e a 2ª, em 01/11 (2 itens); a
    # consulta e o hemograma de 01/10 ficam antes
    assert bool(p.loc[3, "janela_internacao_completa"]) and p.loc[3, "custo_janela_internacao"] == 60
    assert not p.loc[4, "janela_internacao_completa"] and pd.isna(p.loc[4, "custo_janela_internacao"])
    # só pacientes com câncer e internados: o paciente 1 (biópsia na internação de 2020-01-10)
    w = r.provider_procedure("window")
    assert w[["id_prestador", "cod_prod_med", "custo_total", "n_itens"]].values.tolist() == [[99, BIOPSY, 20, 2]]
    assert w["janela_meses"].tolist() == [1]
    assert r.provider_procedure("window", cut="internado_na_internacao")["custo_total"].tolist() == [20]
    assert r.provider_procedure("window", cut="internado_fora_internacao").empty
    assert r.provider_procedure("window", view=INSTITUTION)["id_prestador"].tolist() == [500]
    assert r.variability("window").set_index("cod_prod_med").loc[BIOPSY, "n_prestadores"] == 1
    assert r.manifest["janela_internacao"] == {"meses": 1, "fim_dos_dados": "2020-02-29",
                                               "ultima_internacao_com_janela_completa": "2020-02-01"}


def test_provider_sankey_around_the_first_hospitalization(impact_window):
    """Paciente 1 (pulmão, 1ª internação em 10/01/2020): RX em set/2019 (-6 a -3m), tomografia em dez/2019
    (-3 a 0m) e a biópsia na internação, todos do prestador 99. Com janela de 1 mês, não há períodos depois."""
    r = impact_window
    base = r.sankey()
    assert set(base["id_pessoa"]) == {1}
    assert r.manifest["config"]["periodos_sankey"] == ["-6 a -3m", "-3 a 0m", "1ª internação"]
    assert set(base["janela"]) == {"-6 a -3m", "-3 a 0m", "1ª internação"}
    pres = provider_presence(base, r.providers(), "prestador")
    s = ProviderSankey(pres, [1], r.manifest["config"]["periodos_sankey"])
    assert s.dominants().loc[1].tolist() == ["99 · tipo não informado"] * 3
    assert len(s.figure().data) == 1
    inst = provider_presence(r.sankey(INSTITUTION), r.providers(INSTITUTION), "tipo_prestador")
    s = ProviderSankey(inst, [1], r.manifest["config"]["periodos_sankey"])
    assert s.dominants().loc[1].tolist() == ["sem item com valor", "sem item com valor", "HOSPITAL"]


def test_comparison_between_cuts_and_price_x_quantity(impact):
    c = cut_comparison(impact, "year", "requisitante", year=2019, min_providers=2).set_index("cod_prod_med")
    glucose = c.loc[GLUCOSE]                       # pacientes 2 (prestador 99) e 4 (77), nunca internados
    assert glucose["n_prestadores"] == 2 and glucose["custo_medio_paciente_nao_internado"] == 10
    assert pd.isna(glucose["custo_medio_paciente_internado"]) and glucose["procedimento"] == "GLICOSE"
    assert pd.isna(glucose["custo_medio_paciente_fora_internacao"])   # o "fora" é só de quem foi internado
    assert {"razao_internado_nao_internado", "razao_na_fora_internacao"} <= set(c.columns)
    assert BIOPSY not in c.index                   # 1 prestador só
    assert list(procedure_options(impact, "year", "requisitante", year=2019)) == [GLUCOSE]
    prov = procedure_providers(impact, "year", "requisitante", GLUCOSE, year=2019)
    assert set(prov["id_prestador"]) == {77, 99}
    assert (prov["custo_medio_item"] == 10).all() and (prov["itens_por_paciente"] == 1).all()
    h = hospitalization_summary(impact).set_index("cancer")
    assert h.loc["pulmao", "pacientes"] == 3 and h.loc["pulmao", "internados"] == 1
    assert h.loc["todos os pacientes", "internados"] == 2 and h.loc["todos os pacientes", "internacoes"] == 3


def test_price_quantity_figure_ignores_extremes():
    """Prestador com poucos pacientes fica fora do gráfico; os eixos vão do percentil 1 ao 99; todo ponto tem
    um tamanho mínimo (senão some perto dos prestadores com milhares de pacientes)."""
    rng = np.random.default_rng(0)
    n = 1000
    tab = pd.DataFrame({"id_prestador": np.arange(n), "tipo_prestador": "MEDICO COOPERADO", "especialidade": None,
                        "n_pacientes": np.r_[np.full(10, 1), rng.integers(5, 5000, n - 10)],
                        "itens_por_paciente": np.r_[np.full(10, 45.0), 1 + rng.exponential(0.5, n - 10)],
                        "custo_medio_item": rng.normal(100, 10, n)})
    tab["custo_medio_paciente"] = tab["itens_por_paciente"] * tab["custo_medio_item"]
    fig, shown, _ = price_quantity_figure(tab, "teste", min_patients=5, rank=(1, 990))
    assert shown == 990 and fig.data[0].marker.sizemin == 5
    assert fig.layout.xaxis.range[1] < 10                    # os 45 itens por paciente (1 paciente) não esticam
    assert 50 < fig.layout.yaxis.range[0] < 100 < fig.layout.yaxis.range[1] < 150
    assert price_quantity_figure(tab, "teste", min_patients=10_000) == (None, 0, 0)


def test_price_quantity_figure_shows_a_range_of_the_most_expensive():
    """Só a faixa do ranking do custo médio por paciente (1 = o mais caro); o padrão são os 50 mais caros."""
    tab = pd.DataFrame({"id_prestador": np.arange(200), "tipo_prestador": "MEDICO COOPERADO", "especialidade": None,
                        "n_pacientes": 10, "itens_por_paciente": 2.0, "custo_medio_item": np.arange(200) + 1.0})
    tab["custo_medio_paciente"] = tab["itens_por_paciente"] * tab["custo_medio_item"]
    assert eligible_providers(tab)["id_prestador"].iloc[0] == 199
    fig, shown, _ = price_quantity_figure(tab, "teste")
    assert shown == 50 and min(fig.data[0].y) == 151.0 and max(fig.data[0].y) == 200.0
    fig, shown, _ = price_quantity_figure(tab, "teste", rank=(51, 60))
    assert shown == 10 and sorted(fig.data[0].y) == [float(v) for v in range(141, 151)]
    assert price_quantity_figure(tab, "teste", rank=(300, 310)) == (None, 0, 0)
    assert not fixed_price(tab)                                   # preço de 1 a 200
    assert fixed_price(tab.assign(custo_medio_item=100.0))        # valor de tabela: só a quantidade varia
    notes = [a.text for a in fig.layout.annotations]              # as medianas escritas nas linhas
    assert any("itens por paciente" in t for t in notes) and any("por item" in t for t in notes)


def test_price_quantity_figure_same_price_is_one_line():
    """Consulta: todos pagaram R$ 113,04, mas custo ÷ itens tem resto de arredondamento (113,04000000000001).
    Os pontos ficam numa linha só, e o eixo não dá zoom na diferença de 0,00000000000001."""
    items = np.array([3482, 661, 1781, 509, 818, 800, 626, 1099, 784, 789])
    tab = pd.DataFrame({"id_prestador": np.arange(10), "tipo_prestador": "MEDICO COOPERADO", "especialidade": None,
                        "n_pacientes": 100, "n_itens": items, "custo_total": items * 113.04})
    tab["custo_medio_item"] = tab["custo_total"] / tab["n_itens"]
    tab["itens_por_paciente"] = tab["n_itens"] / tab["n_pacientes"]
    tab["custo_medio_paciente"] = tab["custo_total"] / tab["n_pacientes"]
    fig, shown, outside = price_quantity_figure(tab, "consulta")
    assert set(fig.data[0].y) == {113.04} and outside == 0
    low, high = fig.layout.yaxis.range
    assert low < 110 and high > 116                    # folga de 5%: a linha fica no meio do gráfico
    assert fixed_price(tab)
    bars, n, price = quantity_bars(tab, "consulta", rank=(1, 3))   # no app: 1 barra por prestador
    assert n == 3 and price == 113.04 and bars.data[0].type == "bar"
    assert list(bars.data[0].y) == ["1º · 0 · MEDICO COOPERADO", "2º · 2 · MEDICO COOPERADO",
                                    "3º · 7 · MEDICO COOPERADO"]          # do mais caro (mais itens) para baixo
    assert quantity_bars(tab, "consulta", min_patients=1_000) == (None, 0, None)


def test_window_needs_the_whole_window_in_the_data(impact):
    """12 meses (o padrão): ninguém tem a janela inteira até 2020-02-29; a tabela sai vazia."""
    assert impact.provider_procedure("window").empty
    assert not impact.patients()["janela_internacao_completa"].any()
    assert impact.manifest["janela_internacao"]["ultima_internacao_com_janela_completa"] == "2019-03-01"


def test_never_deletes_another_folder(base_cost, tmp_path):
    CostPipeline(base_cost).run()
    other = tmp_path / "outra"
    other.mkdir()
    (other / "arquivo.txt").write_text("não apagar", encoding="utf-8")
    cfg = Config("impact", views_base=base_cost.views_base, output=other)
    with pytest.raises(RuntimeError, match="refusing"):
        ImpactPipeline(cfg, cost_output=base_cost.output).run()
    assert (other / "arquivo.txt").exists()
    with pytest.raises(RuntimeError, match="cost folder"):
        ImpactPipeline(Config("impact", views_base=base_cost.views_base, output=base_cost.output),
                       cost_output=base_cost.output).run()
    assert json.loads((base_cost.output / "manifesto.json").read_text(encoding="utf-8"))["n_pacientes"] > 0


INSTITUTION = "recebedor"
BLOOD_COUNT = "40304361"


def test_institution_view_sums_refunds_with_sign(impact):
    """Recebedor: custo = valor x quantidade; o estorno (quantidade -1) desconta; só pacientes com câncer."""
    pp = impact.provider_procedure("month", view=INSTITUTION, cod=BLOOD_COUNT).set_index("id_prestador")
    assert set(pp.index) == {600, 700}                          # o paciente 3 (sem câncer) não entra
    assert pp.loc[600, "custo_total"] == 7 and pp.loc[600, "n_itens"] == 2     # 2 x 7 - 1 x 7
    assert pp.loc[700, "custo_total"] == 10 and pp.loc[700, "n_itens"] == 1    # a linha idêntica cai
    v = impact.variability("year", view=INSTITUTION).set_index("cod_prod_med").loc[BLOOD_COUNT]
    assert v["n_prestadores"] == 2 and v["custo_total"] == 17 and v["media_entre_prestadores"] == 8.5
    q = impact.quality()["contagens"]
    assert q["recebedor_itens_estorno"] == 1 and q["recebedor_custo_estorno_reais"] == -7
    assert q["recebedor_dup_linhas_identicas"] == 1 and q["recebedor_itens_sem_valor"] == 1
    assert q["recebedor_itens_sem_prestador"] == 0
    assert q["recebedor_itens_com_valor"] == 5                 # a seringa (-1, sem valor) não conta


def test_institution_view_uses_the_hospitalizations(impact):
    inside = impact.provider_procedure("month", view=INSTITUTION, cut="internado_na_internacao", cod=BIOPSY)
    assert inside["id_prestador"].tolist() == [500] and inside["custo_total"].tolist() == [150]
    prov = impact.providers(INSTITUTION).set_index("id_prestador")
    assert prov.loc[600, "tipo_prestador"] == "LABORATORIO" and prov.loc[600, "n_pacientes"] == 1
    assert impact.manifest["config"]["visoes"] == ["requisitante", INSTITUTION]
    assert impact.manifest["periodo"][INSTITUTION] == {"primeiro_mes": "2020-01", "ultimo_mes": "2020-01"}
    # as dimensões dos códigos juntam as visões e o requisitante continua igual
    assert impact.provider_procedure("year", cod=GLUCOSE)["visao"].unique().tolist() == ["requisitante"]


def test_cost_corrected_by_inflation_in_both_views(base_cost, tmp_path):
    """Com a inflação, as duas visões somam o custo corrigido: o do requisitante vem dos procedimentos; o do
    recebedor fica de tabela em _linhas/ e é corrigido na leitura, com a tabela do custo."""
    from dataclasses import replace
    from trajectories.domains.cost.build.inflation import inflation_table
    cost_cfg = replace(base_cost, inflation_index="ipca")
    CostPipeline(cost_cfg).run()
    cfg = Config("impact", views_base=base_cost.views_base, output=tmp_path / "saida_impacto")
    ImpactPipeline(cfg, cost_output=base_cost.output).run()
    impact = ImpactRepository(cfg.output)
    f = inflation_table("ipca", cost_cfg.inflation_base_month).set_index("mes").loc["2020-01-01", "fator"]
    pp = impact.provider_procedure("month", view=INSTITUTION, cod=BLOOD_COUNT).set_index("id_prestador")
    assert pp.loc[600, "custo_total"] == pytest.approx(7 * f) and pp.loc[700, "custo_total"] == pytest.approx(10 * f)
    inside = impact.provider_procedure("month", cut="internado_na_internacao", cod=BIOPSY)
    assert inside["custo_total"].tolist() == [pytest.approx(20 * f)]
    assert impact.manifest["custos"]["inflacao"] == {"indice": "ipca", "mes_base": cost_cfg.inflation_base_month}
    rows = pd.concat(pd.read_parquet(p) for p in (cfg.output / "_linhas" / INSTITUTION).glob("bucket=*/*.parquet"))
    assert rows.loc[rows["id_prestador"] == 700, "custo"].sum() == 10          # _linhas/: de tabela


def test_institution_rows_are_kept_between_runs(base_cost, tmp_path):
    """Rodar de novo não relê o recebedor (_linhas/ fica); o custo reprocessado faz reler (_linhas/ é refeita)."""
    CostPipeline(base_cost).run()
    cfg = Config("impact", views_base=base_cost.views_base, output=tmp_path / "saida_impacto")
    first = ImpactPipeline(cfg, cost_output=base_cost.output).run()
    rows = cfg.output / "_linhas"
    witness = rows / "testemunha.txt"                 # some se _linhas/ for apagada
    witness.write_text("x", encoding="utf-8")
    second = ImpactPipeline(cfg, cost_output=base_cost.output).run()
    assert witness.exists() and second["anos"] == first["anos"]
    assert ImpactRepository(cfg.output).quality()["contagens"]["recebedor_itens_estorno"] == 1
    saved = json.loads((rows / "_regras.json").read_text(encoding="utf-8"))
    (rows / "_regras.json").write_text(json.dumps({**saved, "custos_gerado_em": "outro"}), encoding="utf-8")
    third = ImpactPipeline(cfg, cost_output=base_cost.output).run(clean_rows=True)
    assert not witness.exists() and third["competencias_recebedor"] == ["2020-01"]
    assert not rows.exists()                          # --clean-staging


def test_cli_parses_impact_commands():
    """O CLI importa e reconhece os comandos do impact (um erro de sintaxe nele não aparece em outro teste)."""
    from trajectories import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["impact", "process", "-h"])
    assert e.value.code == 0


def test_procedures_have_category(impact):
    """Impacto: a tabela de procedimentos (um código por linha) tem a categoria do rótulo; `impact
    categories` refaz só ela."""
    from dataclasses import replace
    codes = impact.procedures().set_index("cod_prod_med")
    assert codes.loc[BIOPSY, "categoria"] == "exames laboratoriais"
    assert codes.loc[GLUCOSE, "categoria"] == "exames laboratoriais"
    cfg = Config("impact", views_base=impact.folder, output=impact.folder)
    cfg = replace(cfg, label_categories={"biopsia": ["biopsia"]})
    manifest, counts = ImpactPipeline(cfg).write_categories()
    codes = ImpactRepository(impact.folder).procedures().set_index("cod_prod_med")
    assert codes.loc[BIOPSY, "categoria"] == "biopsia" and pd.isna(codes.loc[GLUCOSE, "categoria"])
    assert manifest["categorias_rotulo"] == {"biopsia": ["biopsia"]} and counts.sum() == len(codes)
