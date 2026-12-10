"""Processamento de custo: view requisitante (a mesma do clínico) -> procedimentos (todos os itens, cada
um com seu custo) e séries de custo. A view executante só é lida para o CID."""
import json

import pandas as pd
import pytest

from trajectories.domains.cost.build.series import ALL_CANCERS
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.cleaning import ProcedureCleaning
from trajectories.domains.cost.query.repository import CostRepository, cost_by_cancer_figure, fill_gaps


@pytest.fixture
def cost(base_cost):
    CostPipeline(base_cost).run()
    return CostRepository(base_cost.output)


def test_procedures_come_from_requisitante(cost, base_cost):
    assert (base_cost.output / "procedimentos").is_dir() and not (base_cost.output / "eventos").exists()
    man = json.loads((base_cost.output / "manifesto.json").read_text(encoding="utf-8"))
    assert man["config"]["view_itens"] == "requisitante" and man["config"]["nome_itens"] == "procedimentos"
    assert man["config"]["tipos_item"] == []
    # 22 linhas em jan - id -1 - datas 1900/9999 - 1 linha idêntica = 18, + a biópsia refaturada em fev
    assert man["n_procedimentos"] == 19


def test_all_items_every_charge_counts(cost):
    p1 = cost.patient_items(1)
    assert len(p1) == 6                                       # a biópsia refaturada conta duas vezes (custo)
    assert "MATERIAL" in set(p1["tipo"])                      # material entra (eventos o descartam)
    syringe = p1[p1["tipo"] == "MATERIAL"].iloc[0]
    assert pd.isna(syringe["custo"]) and not syringe["oncologico"]               # -1 = sem valor
    assert p1["custo"].sum() == 50 and p1.loc[p1["oncologico"], "custo"].sum() == 20
    carbo = cost.patient_items(2).set_index("procedimento").loc["CARBOPLATINA (QUIMIOTERAPIA)"]
    assert bool(carbo["oncologico"]) and pd.isna(carbo["custo"])
    c = cost.quality()["contagens"]
    assert c["dup_linhas_identicas"] == 1 and c["descartado_paciente_invalido"] == 1
    assert c["procedimentos_sem_valor"] == 2 and "dup_entre_competencias" not in c


def test_same_groups_as_clinical(cost, repo):
    """A coorte (DRG + CID) é a mesma nos dois processamentos."""
    pc = cost.patients().set_index("id_pessoa")
    pk = repo.patients().set_index("id_pessoa")
    for pid in pk.index:
        assert pc.loc[pid, "grupo"] == pk.loc[pid, "grupo"]
        assert str(pc.loc[pid, "tipo_cancer"]) == str(pk.loc[pid, "tipo_cancer"])
    assert pc.loc[2, "custo_total"] == 20 and pc.loc[2, "n_sem_valor"] == 1
    assert pc.loc[1, "custo_total"] == 50 and pc.loc[7, "n_procedimentos"] == 0     # 7: só CID
    assert pc.loc[2, "sentinela_data"] == pk.loc[2, "sentinela_data"]


def test_rebuild_patients_of_cost(cost, base_cost):
    man = CostPipeline(base_cost).rebuild_patients()
    assert man["n_procedimentos"] == 19 and man["grupos"]["cancer_com_sentinela"] == 3


def test_cleaning_like_the_clinical_one(cost):
    cs = ProcedureCleaning(cost.quality(), cost.manifest)
    f = cs.funnel().set_index("etapa")
    assert f.loc["Linhas lidas", "motivo"].startswith("view requisitante")
    assert f["restantes"].iloc[-1] == cost.manifest["n_procedimentos"] == 19
    assert cs.groups()["grupo"].tolist() == ["cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"]
    assert cs.others().empty                                                 # todo contador tem lugar
    assert cs.funnel_figure().data[0].x[-1] == "Procedimentos finais"


def test_patient_cost_series_per_month_and_year(cost):
    t = cost.trajectory(1)                     # 06/2019, 09/2019, 12/2019: R$ 10 cada; 01/2020: 2 biópsias + seringa
    month = t.cost_series("month")
    assert month["mes"].tolist() == list(pd.date_range("2019-06-01", "2020-01-01", freq="MS"))
    jan = month.set_index("mes").loc["2020-01-01"]
    assert jan["custo"] == 20 and jan["custo_oncologico"] == 20
    assert jan["n_procedimentos"] == 3 and jan["n_sem_valor"] == 1
    assert month["custo"].sum() == 50 and (month["custo"] == 0).sum() == 4      # meses vazios = 0
    year = t.cost_series("year").set_index("ano")
    assert year["custo"].to_dict() == {2019: 30, 2020: 20}
    assert len(t.cost_series("month", complete=False)) == 4                     # gravado: só meses com itens
    t.cost_figure("day"), t.cost_figure("month"), t.cost_figure("year")
    assert t.cost_series("day")["custo"].sum() == 50                             # o diário vem na trajetória
    days = t.cost_figure("day", pd.Timestamp("2020-01-01"), pd.Timestamp("2020-12-31"))   # 1 ano no diário
    assert len(days.data[0].x) == 366 and sum(days.data[0].y) == 20              # o ano todo; vazios = 0
    c = t.cards()
    assert c["Custo total (R$)"] == 50 and c["Procedimentos"] == 6 and c["Com valor"] == "5 (83%)"
    assert fill_gaps(t.monthly, "month").equals(month)


def test_cost_by_cancer(cost):
    month = cost.cost_by_cancer("month").set_index(["cancer", "mes"])
    # pulmão: pacientes 1 (R$ 20 em 2020-01) e 2 (só a quimioterapia, sem valor, em 2020-01)
    lung = month.loc[("pulmao", pd.Timestamp("2020-01-01"))]
    assert lung["custo"] == 20 and lung["n_pacientes"] == 2
    assert month.loc[("colorretal", pd.Timestamp("2019-11-01")), "custo"] == 10
    # todo câncer tem todos os meses dos dados; mês sem procedimentos = 0
    assert month.loc["pulmao"].index.tolist() == list(pd.date_range("2019-03-01", "2020-01-01", freq="MS"))
    empty = month.loc[("pulmao", pd.Timestamp("2019-04-01"))]
    assert empty["custo"] == 0 and empty["n_pacientes"] == 0
    assert "custo_por_paciente" not in month.columns
    # ordem das regras, os 3 juntos por último; próstata (paciente 7) não tem procedimento no requisitante
    assert list(dict.fromkeys(cost.cost_by_cancer("month")["cancer"])) == ["pulmao", "colorretal", ALL_CANCERS]
    year = cost.cost_by_cancer("year").set_index(["cancer", "ano"])
    assert year.loc[(ALL_CANCERS, 2019), "custo"] == 60 and year.loc[(ALL_CANCERS, 2020), "n_pacientes"] == 2
    s = cost.cancer_summary().set_index("cancer")
    assert s.loc["pulmao", "pacientes"] == 3                 # 1, 2 e 6 (6 não tem procedimento)
    assert s.loc["prostata", "pacientes"] == 1 and s.loc["prostata", "custo"] == 0
    assert s.loc[ALL_CANCERS, "custo"] == 80                 # 1 (50) + 2 (20) + 4 (10)
    fig = cost_by_cancer_figure(cost.cost_by_cancer("month"), "month", "custo_oncologico")
    assert fig.layout.xaxis.dtick == "M1"                    # um tick por mês: sem rótulos repetidos


def test_daily_series_is_the_bottom_up_base(cost):
    """Diário = soma dos procedimentos do dia; mensal = soma do diário; anual = soma do mensal."""
    items = cost.patient_items(1)
    day = cost.series("day", 1)
    assert len(day) == items["data"].dt.normalize().nunique()             # 1 linha por dia com procedimento
    by_day = items.groupby(items["data"].dt.normalize())["custo"].sum()
    assert day.set_index("dia")["custo"].equals(by_day.rename_axis("dia").astype(day["custo"].dtype))
    assert day["n_procedimentos"].sum() == len(items) and day["custo"].sum() == 50
    month = cost.series("month", 1).set_index("mes")
    from_days = day.assign(mes=day["dia"].dt.to_period("M").dt.start_time).groupby("mes")[["custo", "n_procedimentos"]].sum()
    pd.testing.assert_frame_equal(month[["custo", "n_procedimentos"]], from_days, check_dtype=False)
    full = cost.cost_series(1, "day")                                     # dias sem procedimento = 0
    assert len(full) == (day["dia"].max() - day["dia"].min()).days + 1 and full["custo"].sum() == 50
    assert (cost.folder / "series" / "diario").is_dir() and not (cost.folder / "series" / "por_cancer_diario.parquet").exists()


def test_inflation_factor_table():
    """fator = índice do mês ÷ índice do mês-base: 1 no mês-base; de um mês para o seguinte, a variação do
    IPCA. Trocar o mês-base só muda o nível (a razão entre dois meses é a mesma)."""
    from trajectories.domains.cost.build.inflation import inflation_table
    t = inflation_table("ipca", "2025-06").set_index("mes")
    assert t.index[0] == pd.Timestamp("2015-01-01") and t.index[-1] == pd.Timestamp("2025-12-01")
    assert t.loc["2025-06-01", "fator"] == pytest.approx(1) and t["indice"].eq("ipca").all()
    feb, jan = t.loc["2020-02-01"], t.loc["2020-01-01"]
    assert feb["fator"] / jan["fator"] == pytest.approx(1 + feb["variacao_mensal"] / 100)
    other = inflation_table("ipca", "2015-01").set_index("mes")["fator"]
    ratio = t["fator"] / other
    assert ratio.max() == pytest.approx(ratio.min())
    with pytest.raises(ValueError, match="Base month"):
        inflation_table("ipca", "2030-01")
    with pytest.raises(ValueError, match="Unknown inflation index"):
        inflation_table("inpc", "2025-06")
    none = inflation_table(None, "2015-01")                              # sem correção
    assert none["fator"].eq(1).all() and none["indice"].eq("nenhum").all()


def test_corrected_cost_everywhere(base_cost):
    """custo = custo_tabela × fator do mês nos procedimentos; pacientes, séries e custo por câncer somam o
    corrigido. A inflação usada fica em inflacao.parquet e no manifesto. `cost inflation` refaz só o custo
    corrigido (outra inflação, ou processamento de antes dela), sem ler as views."""
    from dataclasses import replace
    from trajectories.domains.cost.build.inflation import inflation_table
    cfg = replace(base_cost, inflation_index="ipca", inflation_base_month="2015-01")
    CostPipeline(cfg).run()
    cost = CostRepository(cfg.output)
    factor = inflation_table("ipca", "2015-01").set_index("mes")["fator"]
    items = cost.patient_items(1)
    assert list(items.columns).index("custo_tabela") == list(items.columns).index("custo") + 1
    months = items["data"].dt.to_period("M").dt.start_time
    assert items["custo"].to_numpy() == pytest.approx(items["custo_tabela"].to_numpy() * factor[months].to_numpy(),
                                                      nan_ok=True)
    assert items["custo_tabela"].sum() == 50                            # o valor da view
    assert cost.patients().set_index("id_pessoa").loc[1, "custo_total"] == pytest.approx(items["custo"].sum())
    month = cost.series("month", 1).set_index("mes")
    assert month.loc["2020-01-01", "custo"] == pytest.approx(20 * factor["2020-01-01"])   # 2 biópsias de R$ 10
    assert month["custo"].sum() == pytest.approx(items["custo"].sum())
    s = cost.cancer_summary().set_index("cancer")
    total = cost.patients().set_index("id_pessoa").loc[[1, 2, 4], "custo_total"].sum()
    assert s.loc[ALL_CANCERS, "custo"] == pytest.approx(total)
    assert cost.manifest["inflacao"] == {"indice": "ipca", "mes_base": "2015-01"}
    saved = pd.read_parquet(cost.layout.inflation)
    assert len(saved) == len(factor) and saved["indice"].eq("ipca").all()

    manifest = CostPipeline(replace(cfg, inflation_base_month="2020-01")).write_inflation()
    again = CostRepository(cfg.output)
    assert manifest["inflacao"]["mes_base"] == "2020-01" and manifest["gerado_em"] == cost.manifest["gerado_em"]
    assert again.series("month", 1).set_index("mes").loc["2020-01-01", "custo"] == pytest.approx(20)   # fator 1
    assert again.patients().set_index("id_pessoa").loc[1, "custo_total"] == pytest.approx(again.patient_items(1)["custo"].sum())
    assert again.patient_items(1)["custo_tabela"].sum() == 50

    # processamento de antes da inflação (sem custo_tabela): o custo gravado é o de tabela
    for f in (cfg.output / "procedimentos").glob("*.parquet"):
        d = pd.read_parquet(f)
        d.assign(custo=d["custo_tabela"]).drop(columns="custo_tabela").to_parquet(f, index=False)
    CostPipeline(cfg).write_inflation()
    assert CostRepository(cfg.output).patient_items(1)["custo"].to_numpy() == pytest.approx(items["custo"].to_numpy(),
                                                                                           nan_ok=True)


def test_every_label_has_a_category():
    """Todo rótulo que as regras produzem cai numa das 10 categorias (consulta: x e outros: x pelo prefixo;
    medicamento e material, pelo rótulo exato, em categoria própria)."""
    from trajectories.config import rules
    from trajectories.core.build.categories import label_category
    labels = [label for _, label in rules.PROCEDURE_GROUPS] + list(rules.UNMATCHED_BY_TYPE.values())
    labels += ["consulta: oncologia", "outros", "outros: material", "outros: medicamento", "outros: taxa",
               "outros: servico complementar"]
    cats = label_category(pd.Series(labels), rules.LABEL_CATEGORIES)
    assert cats.notna().all() and set(cats) <= set(rules.LABEL_CATEGORIES)
    by_label = dict(zip(labels, cats))
    assert by_label["consulta: oncologia"] == "consultas ambulatoriais"
    assert by_label["outros: medicamento"] == "medicamentos" and by_label["outros: material"] == "materiais"
    assert by_label["outros"] == by_label["outros: taxa"] == by_label["outros: servico complementar"] == \
        "servicos complementares"
    assert by_label["cirurgia e procedimentos"] == "cirurgias" and by_label["biopsia"] == "exames laboratoriais"
    assert label_category(pd.Series(["rotulo novo", None]), rules.LABEL_CATEGORIES).isna().all()


def test_category_column_without_reprocessing(cost, base_cost):
    """O processamento grava a categoria; mudar as categorias não muda a assinatura nem exige --force:
    `cost categories` refaz só a coluna."""
    from dataclasses import replace
    p1 = cost.patient_items(1).set_index("procedimento")
    assert list(cost.patient_items(1).columns).index("categoria") == list(cost.patient_items(1).columns).index("rotulo") + 1
    assert p1.loc["TOMOGRAFIA DE TORAX", "categoria"] == "exames de imagem"
    assert p1.loc["SERINGA DESCARTAVEL 10 ML", "categoria"] == "materiais"   # outros: material
    assert cost.manifest["categorias_rotulo"]["exames de imagem"][0] == "tomografia"

    changed = {**base_cost.label_categories, "tomografia": ["tomografia"],
               "exames de imagem": [x for x in base_cost.label_categories["exames de imagem"] if x != "tomografia"]}
    cfg = replace(base_cost, label_categories=changed)
    assert cfg.signature() == base_cost.signature()
    manifest, counts = CostPipeline(cfg).write_categories()
    assert manifest["n_procedimentos"] == 19 and counts.sum() == 19
    again = CostRepository(base_cost.output)
    assert again.patient_items(1).set_index("procedimento").loc["TOMOGRAFIA DE TORAX", "categoria"] == "tomografia"
    assert again.manifest["categorias_rotulo"]["tomografia"] == ["tomografia"]
    assert list(again.series("month", 1)["custo"]) == list(cost.series("month", 1)["custo"])   # séries intactas
    CostPipeline(cfg).run()                                   # mesma assinatura: retoma sem --force
