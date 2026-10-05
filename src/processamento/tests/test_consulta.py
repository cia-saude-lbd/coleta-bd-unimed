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


def test_resumo_limpeza(repo):
    from trajetorias.consulta.limpeza import ResumoLimpeza
    lz = ResumoLimpeza(repo.qualidade(), repo.manifesto)
    f = lz.funil().set_index("etapa")
    assert f.loc["Linhas lidas", "restantes"] == repo.qualidade()["contagens"]["linhas_lidas"]
    assert f["restantes"].iloc[-1] == repo.manifesto["n_eventos"] == len(repo.eventos_de())
    assert f.loc["Linhas idênticas", "removidas"] == 1 and f.loc["Refaturamento", "removidas"] == 1
    assert f.loc["Item não clínico", "removidas"] == 1                       # seringa
    d = lz.dimensoes()
    assert d.loc["linhas colapsadas em 1 por paciente", "pessoa"] == 1
    assert d.loc["pacientes TITULAR e DEPENDENTE ao mesmo tempo", "pessoa"] == 1
    assert lz.grupos()["pacientes"].sum() == repo.manifesto["n_pacientes"]
    assert lz.outros().empty                                                 # todo contador tem lugar
    lz.figura_funil()


def test_mes_relativo_sentinela_em_meses_inteiros():
    from trajetorias.consulta.repositorio import Trajetoria
    datas = ["2015-01-07", "2015-01-21", "2015-02-07", "2014-12-24", "2014-12-07", "2014-10-01"]
    t = Trajetoria(1, pd.Series({"sentinela_data": pd.Timestamp("2015-01-07")}),
                   pd.DataFrame({"data": pd.to_datetime(datas)}))
    # dia do sentinela e 14 dias depois = mês 0; 31 dias depois = 1; 14 e 31 dias antes = -1 e -2
    assert t.relativa()["mes_relativo_sentinela"].tolist() == [0, 0, 1, -1, -2, -4]
    sem = Trajetoria(2, pd.Series(dtype=object), pd.DataFrame({"data": pd.to_datetime(datas)}))
    assert sem.relativa()["mes_relativo_sentinela"].isna().all()


def test_sankey_da_presenca_igual_aos_eventos(repo):
    """O app usa a presença pré-calculada; tem de dar o mesmo que a partir dos eventos."""
    ids = repo.coorte("cancer")
    pac = repo.pacientes()
    pres = repo.presenca_sankey()
    for ignorar in ((), ("tomografia",)):
        a = AnaliseSankey(repo.eventos_de(ids), pac, ignorar=ignorar)
        b = AnaliseSankey.da_presenca(pres, pac[pac["id_pessoa"].isin(ids)], ignorar=ignorar)
        for filtros in ([], [("-3 a 0m", "tomografia")], [("sentinela", "biopsia")]):
            assert a.pacientes(filtros) == b.pacientes(filtros)
            pd.testing.assert_frame_equal(a.dominantes(filtros), b.dominantes(filtros))
            pd.testing.assert_frame_equal(a.ranking(filtros), b.ranking(filtros), check_dtype=False)
    so_pulmao = pac[pac["id_pessoa"].isin(repo.coorte("cancer", "pulmao"))]
    assert AnaliseSankey.da_presenca(pres, so_pulmao).base == {1, 2}


def test_presenca_salva_e_renovada(repo):
    import os
    import time
    pres = repo.presenca_sankey()
    arqs = list((repo.pasta / "_cache").glob("sankey_presenca_*.parquet"))
    assert len(arqs) == 1 and set(pres["id_pessoa"]) == {1, 2}
    antes = arqs[0].stat().st_mtime
    t = time.time() + 10
    os.utime(repo.layout.manifesto, (t, t))                 # processamento refeito
    repo.presenca_sankey()
    assert arqs[0].stat().st_mtime > antes                  # recalculada


def test_sankey_demais_eventos(repo):
    """Fora do top_k vira "demais eventos" (não "outros", que confunde com os rótulos "outros: ...")."""
    a = AnaliseSankey(repo.eventos_de(repo.coorte("cancer")), repo.pacientes())
    nos, _ = a.fluxos(top_k=1)
    assert "demais eventos" in set(nos["rotulo"]) and "outros" not in set(nos["rotulo"])


def test_idade_atual_pela_data_de_nascimento(repo):
    from trajetorias.consulta.repositorio import idade_em
    nasc = pd.Series(pd.to_datetime(["1983-09-17", "1983-09-17", "2000-02-29"]))
    assert idade_em(nasc, "2026-06-22").tolist()[:2] == [42, 42]          # = coluna idade da view
    assert idade_em(nasc, "2026-09-17").tolist()[:2] == [43, 43]          # faz aniversário no dia
    assert idade_em(nasc, "2026-09-16").tolist()[0] == 42
    pac = repo.pacientes().set_index("id_pessoa")
    esperado = idade_em(pac["data_nascimento"], pd.Timestamp.today().normalize())
    assert pac["idade_atual"].equals(esperado)



def test_comorbidades_como_linha_do_tempo(repo):
    from trajetorias.consulta.comorbidades import (coluna_descricao, colunas_de_data, figura_comparada,
                                                   linha_do_tempo)
    com = repo.detalhe("comorbidades", 1)
    assert colunas_de_data(com) == ["dat_evento"]                      # data_atualizacao não é clínica
    assert coluna_descricao(com) == "dsc_comorbidade"
    tl = linha_do_tempo(com, "dat_evento", "dsc_comorbidade")
    assert tl["comorbidade"].tolist() == ["Hipertensão não complicada", "Diabetes não complicada", "DPOC"]
    assert tl["classificacao"].tolist() == ["OURO", "PRATA", "BRONZE"]           # programa HAS ficou fora
    fig = figura_comparada(repo.trajetoria(1), tl, "mês")
    nomes = {tr.name for tr in fig.data}
    assert {"registrada antes do sentinela", "registrada depois do sentinela"} <= nomes
    antes = next(tr for tr in fig.data if tr.name == "registrada antes do sentinela")
    assert list(antes.y) == ["Hipertensão não complicada", "Diabetes não complicada"]  # DPOC é depois
    assert any(sh.type == "rect" for sh in fig.layout.shapes)                        # faixa dos 24 meses
    rng = fig.layout.xaxis.range
    assert pd.Timestamp(rng[0]) < pd.Timestamp("2018-03-01")                         # eixo cobre as comorbidades


def test_comorbidades_escolhe_coluna_de_data_pelo_nome():
    from trajetorias.consulta.comorbidades import colunas_de_data
    df = pd.DataFrame({"id_pessoa": [1], "dat_atualizacao": ["2020-01-01"], "dat_diagnostico": ["2019-01-01"],
                       "dat_vazia": [None], "dsc_comorbidade": ["X"]})
    assert colunas_de_data(df) == ["dat_diagnostico"]                    # atualização não é data clínica


def test_idade_no_sentinela_em_anos_completos(repo, tmp_path):
    """Também corrige processamentos antigos, que gravaram a idade com decimal (ex.: 83.4)."""
    from trajetorias.consulta.repositorio import RepositorioTrajetorias, idade_em
    sent = pd.Series(pd.to_datetime(["2020-01-10", "2020-05-01", "2020-04-30", None]))
    nasc = pd.Series(pd.to_datetime(["1951-05-01", "1951-05-01", "1951-05-01", "1951-05-01"]))
    assert idade_em(nasc, sent).tolist()[:3] == [68, 69, 68] and pd.isna(idade_em(nasc, sent)[3])

    arq = repo.layout.pacientes                          # simula um pacientes.parquet antigo
    antigo = pd.read_parquet(arq)
    antigo["idade_no_sentinela"] = antigo["idade_no_sentinela"].astype("float") + 0.7
    antigo.to_parquet(arq, index=False)
    p = RepositorioTrajetorias(repo.pasta).pacientes().set_index("id_pessoa")
    assert p.loc[1, "idade_no_sentinela"] == 68



def test_separa_comorbidades_de_programas(repo):
    from trajetorias.consulta.comorbidades import separar
    comorb, prog = separar(repo.detalhe("comorbidades", 1), pd.Timestamp("2020-01-10"))
    assert comorb["comorbidade"].tolist() == ["Hipertensão não complicada", "Diabetes não complicada", "DPOC"]
    assert comorb["mes_relativo_sentinela"].tolist() == [-23, -2, 1]
    has = prog.iloc[0]
    assert has["programa"] == "HAS" and has["cid"] == "I10" and has["lesao_orgao_alvo"] == "sim"
    assert has["categoria_lesao"] == "CARDIO" and has["data"] == pd.Timestamp("2019-08-05")
    assert has["outros"] == "Fonte: RCS"


def test_programa_sem_processo_judicial():
    from trajetorias.consulta.comorbidades import separar
    df = pd.DataFrame({"codigo": ["UNIMEDBH"], "atributos": ['{"ComLiminarAberta":"SIM","NumeroProcesso":"5161274-07"}'],
                       "dsc_comorbidade": [None]})
    _, prog = separar(df)
    assert "5161274" not in str(prog["outros"].iloc[0]) and "ComLiminarAberta: SIM" in prog["outros"].iloc[0]
