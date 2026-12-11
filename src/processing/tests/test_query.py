"""Consulta: repositório e Sankey sobre o processamento gravado."""
import os
import time

import pandas as pd

from trajectories.domains.clinical.query.cleaning import EventCleaning
from trajectories.domains.clinical.query.sankey import SankeyAnalysis, sankey_presence
from trajectories.core.query.repository import Trajectory, TrajectoryRepository, age_at


def test_sankey(repo):
    ids = repo.cohort("cancer_com_sentinela")
    a = SankeyAnalysis(repo.items_of(ids), repo.patients())
    assert a.base == {1, 2, 7}                                   # 7: só CID, sem eventos
    dom = a.dominants()
    assert dom.loc[1, "-3 a 0m"] == "tomografia"
    assert dom.loc[2, "-6 a -3m"] == "tomografia"
    assert dom.loc[1, "sentinela"] == "biopsia"
    # filtro: quem fez tomografia nos 3 meses antes do diagnóstico
    assert a.patients([("-3 a 0m", "tomografia")]) == {1}
    assert a.patients([("-3 a 0m", "tomografia"), ("sentinela", "quimioterapia")]) == set()
    rk = a.ranking()
    assert rk.loc[rk["janela"] == "-3 a 0m", "rotulo"].tolist() == ["tomografia"]
    assert rk.loc[rk["janela"] == "-12 a -6m", "pacientes"].sum() == 2   # consulta (1) e glicose (2)
    nodes, links = a.flows()
    assert links["pacientes"].sum() == 3 * (len(a.order) - 1)   # cada paciente em cada transição
    a.figure()                                                   # monta sem erro


def test_empty_cohort(repo):
    empty = repo.items_of([])
    assert empty.empty and "rotulo" in empty.columns
    assert SankeyAnalysis(empty, repo.patients()).ranking().empty


def test_series_per_period(repo):
    t = repo.trajectory(1)                      # eventos em 06/2019, 09/2019, 12/2019, 01/2020
    s = t.series("month")
    assert list(s.index) == list(pd.date_range("2019-06-01", "2020-01-01", freq="MS"))
    assert s["total"].sum() == 4 and s.loc["2019-07-01", "total"] == 0   # período vazio = 0
    assert set(s.columns) == {"total", "consulta: pneumologia", "raio-x", "tomografia", "biopsia"}
    assert list(t.series("month", ["biopsia"]).columns) == ["total", "biopsia"]
    assert t.series("week")["total"].sum() == 4 and t.series("day")["total"].sum() == 4
    assert t.auto_granularity() == "week"                                 # ~7 meses de histórico
    t.line_figure("week", start="2019-09-01")
    year = t.series("year")                                               # 3 eventos em 2019, 1 em 2020
    assert list(year.index) == [pd.Timestamp("2019-01-01"), pd.Timestamp("2020-01-01")]
    assert year["total"].tolist() == [3, 1]
    fig = t.line_figure("year")
    assert fig.layout.xaxis.tickformat == "%Y" and any(s.type == "line" for s in fig.layout.shapes)  # sentinela em 2020


def test_cleaning_summary(repo):
    cs = EventCleaning(repo.quality(), repo.manifest)
    f = cs.funnel().set_index("etapa")
    assert f.loc["Linhas lidas", "restantes"] == repo.quality()["contagens"]["linhas_lidas"]
    assert f["restantes"].iloc[-1] == repo.manifest["n_eventos"] == len(repo.items_of())
    assert f.loc["Linhas idênticas", "removidas"] == 1 and f.loc["Refaturamento", "removidas"] == 1
    assert f.loc["Item não clínico", "removidas"] == 1                       # seringa
    d = cs.dimensions()
    assert d.loc["linhas colapsadas em 1 por paciente", "pessoa"] == 1
    assert d.loc["pacientes TITULAR e DEPENDENTE ao mesmo tempo", "pessoa"] == 1
    assert cs.groups()["pacientes"].sum() == repo.manifest["n_pacientes"]
    assert cs.others().empty                                                 # todo contador tem lugar
    cs.funnel_figure()


def test_month_relative_to_sentinel_in_whole_months():
    dates = ["2015-01-07", "2015-01-21", "2015-02-07", "2014-12-24", "2014-12-07", "2014-10-01"]
    t = Trajectory(1, pd.Series({"sentinela_data": pd.Timestamp("2015-01-07")}),
                   pd.DataFrame({"data": pd.to_datetime(dates)}))
    # dia do sentinela e 14 dias depois = mês 0; 31 dias depois = 1; 14 e 31 dias antes = -1 e -2
    assert t.relative_items()["mes_relativo_sentinela"].tolist() == [0, 0, 1, -1, -2, -4]
    without = Trajectory(2, pd.Series(dtype=object), pd.DataFrame({"data": pd.to_datetime(dates)}))
    assert without.relative_items()["mes_relativo_sentinela"].isna().all()


def test_sankey_from_presence_equals_from_events(repo):
    """O app usa a presença pré-calculada; ela tem que dar o mesmo que a partir dos eventos."""
    ids = repo.cohort("cancer_com_sentinela")
    pat = repo.patients()
    pres = sankey_presence(repo)
    for ignore in ((), ("tomografia",)):
        a = SankeyAnalysis(repo.items_of(ids), pat, ignore=ignore)
        b = SankeyAnalysis.from_presence(pres, pat[pat["id_pessoa"].isin(ids)], ignore=ignore)
        for filters in ([], [("-3 a 0m", "tomografia")], [("sentinela", "biopsia")]):
            assert a.patients(filters) == b.patients(filters)
            pd.testing.assert_frame_equal(a.dominants(filters), b.dominants(filters))
            pd.testing.assert_frame_equal(a.ranking(filters), b.ranking(filters), check_dtype=False)
    lung_only = pat[pat["id_pessoa"].isin(repo.cohort("cancer_com_sentinela", "pulmao"))]
    assert SankeyAnalysis.from_presence(pres, lung_only).base == {1, 2}


def test_presence_saved_and_renewed(repo):
    pres = sankey_presence(repo)
    files = list((repo.folder / "_cache").glob("sankey_presenca_*.parquet"))
    assert len(files) == 1 and set(pres["id_pessoa"]) == {1, 2}
    before = files[0].stat().st_mtime
    t = time.time() + 10
    os.utime(repo.layout.manifest, (t, t))                  # processamento refeito
    sankey_presence(repo)
    assert files[0].stat().st_mtime > before                # recalculado


def test_sankey_other_events(repo):
    """Fora do top_k vira "demais eventos" (não "outros", que se confunde com rótulos "outros: ...")."""
    a = SankeyAnalysis(repo.items_of(repo.cohort("cancer_com_sentinela")), repo.patients())
    nodes, _ = a.flows(top_k=1)
    assert "demais eventos" in set(nodes["rotulo"]) and "outros" not in set(nodes["rotulo"])


def test_current_age_from_birth_date(repo):
    birth = pd.Series(pd.to_datetime(["1983-09-17", "1983-09-17", "2000-02-29"]))
    assert age_at(birth, "2026-06-22").tolist()[:2] == [42, 42]          # = coluna idade da view
    assert age_at(birth, "2026-09-17").tolist()[:2] == [43, 43]          # aniversário no dia
    assert age_at(birth, "2026-09-16").tolist()[0] == 42
    pat = repo.patients().set_index("id_pessoa")
    expected = age_at(pat["data_nascimento"], pd.Timestamp.today().normalize())
    assert pat["idade_atual"].equals(expected)


def test_age_at_sentinel_in_whole_years(repo):
    """Também corrige processamentos antigos, que gravavam a idade com decimais (ex.: 83.4)."""
    sent = pd.Series(pd.to_datetime(["2020-01-10", "2020-05-01", "2020-04-30", None]))
    birth = pd.Series(pd.to_datetime(["1951-05-01", "1951-05-01", "1951-05-01", "1951-05-01"]))
    assert age_at(birth, sent).tolist()[:3] == [68, 69, 68] and pd.isna(age_at(birth, sent)[3])

    f = repo.layout.patients                             # simula um pacientes.parquet antigo
    old = pd.read_parquet(f)
    old["idade_no_sentinela"] = old["idade_no_sentinela"].astype("float") + 0.7
    old.to_parquet(f, index=False)
    p = TrajectoryRepository(repo.folder).patients().set_index("id_pessoa")
    assert p.loc[1, "idade_no_sentinela"] == 68


def test_groups_and_cards(repo):
    g = repo.groups()
    assert g["pacientes"].sum() == len(repo.patients()) and g.loc["cancer_com_sentinela", "pacientes"] == 3
    # cancer sempre primeiro e sem_sinal_cancer por último, sejam quais forem as contagens
    assert list(g.index) == ["cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"]
    assert list(repo.manifest["grupos"]) == list(g.index)
    assert g.loc["sem_sinal_cancer", "significado"].startswith("nenhum sinal")
    c = repo.trajectory(1).cards()
    assert list(c.index) == ["Grupo", "Câncer", "Sentinela", "Eventos", "Primeiro evento", "Último evento"]
    assert c["Grupo"] == "cancer_com_sentinela" and c["Sentinela"] == pd.Timestamp("2020-01-10") and c["Eventos"] == 4


def test_comorbidities_relative_to_sentinel_and_in_the_chart(repo):
    """Comorbidades são uma tabela do paciente; a Trajectory só as posiciona no tempo e as desenha."""
    t = repo.trajectory(1)
    com = repo.detail("comorbidades", 1)
    assert t.relative(com)["mes_relativo_sentinela"].tolist() == [-23, -2, 1]
    fig = t.figure_with_comorbidities(com, "month")
    before = next(tr for tr in fig.data if tr.name == "registrada antes do sentinela")
    assert list(before.y) == ["Hipertensão não complicada", "Diabetes não complicada"]  # DPOC é depois
    assert any(sh.type == "rect" for sh in fig.layout.shapes)                         # faixa de 24 meses
    assert pd.Timestamp(fig.layout.xaxis.range[0]) < pd.Timestamp("2018-03-01")      # eixo cobre as comorbidades


def test_events_have_category_and_it_can_be_rewritten(repo, base):
    """Clínico: a mesma coluna categoria do custo; `clinical categories` refaz só ela (sem --force)."""
    from dataclasses import replace
    from trajectories.core.query.repository import TrajectoryRepository
    from trajectories.domains.clinical.pipeline import ClinicalPipeline
    ev = repo.patient_items(1).set_index("procedimento")
    assert ev.loc["TOMOGRAFIA DE TORAX", "categoria"] == "exames de imagem"
    assert ev.loc["CONSULTA EM CONSULTORIO", "categoria"] == "consultas ambulatoriais"   # consulta: pneumologia
    assert repo.manifest["categorias_rotulo"]["internacao"] == ["internacao"]
    cfg = replace(base, label_categories={"so imagem": ["tomografia"]})
    assert cfg.signature() == base.signature()
    ClinicalPipeline(cfg).write_categories()
    ev = TrajectoryRepository(base.output).patient_items(1).set_index("procedimento")
    assert ev.loc["TOMOGRAFIA DE TORAX", "categoria"] == "so imagem"
    assert pd.isna(ev.loc["CONSULTA EM CONSULTORIO", "categoria"])                     # sem categoria: vazio


def test_sankey_by_category(repo):
    """Presença por categoria: n soma os rótulos da categoria; o sentinela vira a categoria do rótulo."""
    from trajectories.config.rules import CATEGORY_COLORS, LABEL_CATEGORIES
    from trajectories.domains.clinical.query.sankey import (presence_by_category, sankey_presence,
                                                            sentinel_by_category)
    pres = sankey_presence(repo)
    by_cat = presence_by_category(pres, LABEL_CATEGORIES)
    assert by_cat["n"].sum() == pres["n"].sum()
    assert set(by_cat["rotulo"]) <= set(LABEL_CATEGORIES) | {"sem categoria"}
    pat = repo.patients()
    cohort = sentinel_by_category(pat, LABEL_CATEGORIES)
    sent = cohort.dropna(subset=["sentinela_data"]).set_index("id_pessoa")["sentinela_evento"]
    assert sent.loc[1] == "exames laboratoriais"                      # biópsia
    a = SankeyAnalysis.from_presence(by_cat, cohort, colors=CATEGORY_COLORS)
    nodes, _ = a.flows()
    assert "exames de imagem" in set(nodes["rotulo"])
    assert a._colors(nodes["rotulo"])["exames de imagem"] == "rgb(74, 134, 232)"   # a cor da categoria
    t = repo.trajectory(1)
    assert t.series("month", by="categoria")["exames de imagem"].sum() == 2        # raio-x + tomografia
