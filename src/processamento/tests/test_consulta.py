"""Consulta: repositório e Sankey sobre o processamento salvo."""
import pandas as pd

from trajetorias.consulta.sankey import AnaliseSankey


def test_sankey(repo):
    ids = repo.coorte("cancer")
    a = AnaliseSankey(repo.eventos_de(ids), repo.pacientes())
    assert a.base == {1, 2}
    dom = a.dominantes()
    assert dom.loc[1, "-3 a 0m"] == "tomografia"
    assert dom.loc[2, "-6 a -3m"] == "tomografia"
    assert dom.loc[1, "sentinela"] == "biopsia"
    # filtro: quem teve tomografia nos 3 meses antes do diagnóstico
    assert a.pacientes([("-3 a 0m", "tomografia")]) == {1}
    assert a.pacientes([("-3 a 0m", "tomografia"), ("sentinela", "quimioterapia")]) == set()
    rk = a.ranking()
    assert rk.loc[rk["janela"] == "-3 a 0m", "rotulo"].tolist() == ["tomografia"]
    assert rk.loc[rk["janela"] == "-12 a -6m", "pacientes"].sum() == 2   # consulta (1) e glicemia (2)
    nos, links = a.fluxos()
    assert links["pacientes"].sum() == 2 * (len(a.ordem) - 1)   # cada paciente em cada transição
    a.figura()                                                   # monta sem erro


def test_coorte_vazia(repo):
    vazio = repo.eventos_de([])
    assert vazio.empty and "rotulo" in vazio.columns
    assert AnaliseSankey(vazio, repo.pacientes()).ranking().empty


def test_serie_por_periodo(repo):
    t = repo.trajetoria(1)                      # eventos em 06/2019, 09/2019, 12/2019, 01/2020
    s = t.serie("mês")
    assert list(s.index) == list(pd.date_range("2019-06-01", "2020-01-01", freq="MS"))
    assert s["total"].sum() == 4 and s.loc["2019-07-01", "total"] == 0   # período vazio = 0
    assert set(s.columns) == {"total", "consulta: pneumologia", "raio-x", "tomografia", "biopsia"}
    assert list(t.serie("mês", ["biopsia"]).columns) == ["total", "biopsia"]
    assert t.serie("semana")["total"].sum() == 4 and t.serie("dia")["total"].sum() == 4
    assert t.granularidade_auto() == "semana"                             # ~7 meses de histórico
    t.figura_linhas("semana", inicio="2019-09-01")
