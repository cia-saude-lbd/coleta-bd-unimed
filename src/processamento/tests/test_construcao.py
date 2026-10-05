"""Construção: peças isoladas (rótulos, limpeza, sentinela) e o pipeline completo."""
import json
from pathlib import Path

import pandas as pd
import pytest

from trajetorias.config.armazenamento import COLUNAS_EVENTO, LayoutSaida
from trajetorias.config.config import Config
from trajetorias.consulta.repositorio import RepositorioTrajetorias
from trajetorias.pipeline import PipelineTrajetorias
from trajetorias.construcao.eventos import Rotulador
from trajetorias.construcao.pacientes import ClassificadorCancerDRG, DetectorSentinela
from trajetorias.construcao.qualidade import RelatorioQualidade, colunas_inuteis, limpar_sentinelas, norm_txt


def test_rotulador():
    r = Rotulador(Config(base_views="."))
    proc = pd.Series(["GLICOSE", "HEMOGRAMA COM PLAQUETAS", "CONSULTA EM CONSULTORIO",
                      "CONSULTA EM CONSULTORIO", "CULTURA, URINA", "ALGO DESCONHECIDO", None])
    tipo = pd.Series(["SERVICO COMPLEMENTAR"] * 2 + ["CONSULTA"] * 2 + ["SERVICO COMPLEMENTAR"] * 3)
    esp = pd.Series(["GENERICA", "GENERICA", "CARDIOLOGIA", "NAO INFORMADO", "GENERICA", "GENERICA", None])
    assert r.rotular(proc, tipo, esp).tolist() == [
        "glicemia", "hemograma", "consulta: cardiologia", "consulta", "cultura",
        "outros: servico complementar", "outros: servico complementar"]
    onco = r.oncologico(pd.Series(["BIOPSIA DE PELE", "GLICOSE", "GLICOSE"]),
                        pd.Series(["GENERICA", "GENERICA", "ONCOLOGIA CLINICA"]))
    assert onco.tolist() == [True, False, True]


def test_falsos_positivos_oncologicos():
    """Casos reais da amostra que a regra pegava por engano (e os que deve continuar pegando)."""
    r = Rotulador(Config(base_views="."))
    proc = pd.Series([
        "ANTIBIOGRAMA (TESTE DE SENSIBILIDADE E ANTIBIOTICOS E QUIMIOTERAPICOS), POR BACTERIA",
        "END COLONOSCOPIA COM OU SEM BIOPSIA EXCLUIDA TAXA VIDEO",
        "ENDOSCOPIA DIGESTIVA ALTA COM BIOPSIA E TESTE DE UREASE (PESQUISA HELICOBACTER PYLORI)",
        "BIOPSIA PROSTATICA - MAIS DE 8 FRAGMENTOS",
        "TAXA CA PROSTATA CURATIVO FASE 01 PACIENTE COM TRATAMENTO ANTINEOPLASICO",
        "ABIRATERONA 250MG VO COMP **QT ORAL** COM AUTORIZACAO",
        "S. HIV - EIE POR COMPONENTE HEMOTERAPICO",
        "TEMPO DE TROMBOPLASTINA PARCIAL ATIVADA",
    ])
    tipo = pd.Series(["SERVICO COMPLEMENTAR"] * 5 + ["MEDICAMENTO"] + ["SERVICO COMPLEMENTAR"] * 2)
    esp = pd.Series(["GENERICA"] * len(proc))
    assert r.oncologico(proc, esp).tolist() == [False, False, False, True, True, True, False, False]
    assert r.rotular(proc, tipo, esp).tolist() == [
        "cultura", "colonoscopia", "endoscopia", "biopsia", "quimioterapia", "quimioterapia",
        "hemoterapia", "coagulacao"]


def test_norm_txt_tira_acento_e_caixa():
    assert norm_txt(pd.Series([" Neoplasias Respiratórias ", None])).tolist() == ["NEOPLASIAS RESPIRATORIAS", ""]


def test_limpar_sentinelas():
    df = pd.DataFrame({"txt": ["NAO INFORMADO", "ok", " "], "data": ["1900-01-01 00:00:00", "2020-01-01", "9999-12-31"],
                       "dias": [-1.0, 3.0, 2.0], "id": [-1, 2, 3]})
    out = limpar_sentinelas(df, numericas_menos_um=("dias",))
    assert out["txt"].isna().tolist() == [True, False, True]
    assert out["data"].isna().tolist() == [True, False, True]
    assert out["dias"].isna().tolist() == [True, False, False]
    assert out["id"].tolist() == [-1, 2, 3]           # chave não é tocada


def test_colunas_inuteis():
    df = pd.DataFrame({"id": [1, 2], "vazia": [None, None], "const": ["A", "A"], "boa": [1, 2]})
    assert colunas_inuteis(df, manter=("id",)) == {"vazia": "100% nula/sentinela", "const": "constante ('A')"}


def test_relatorio_remove_e_registra():
    rel = RelatorioQualidade()
    df = rel.remover_colunas("x", pd.DataFrame({"id": [1, 2], "vazia": [None, None]}), manter=("id",))
    assert list(df.columns) == ["id"] and rel.colunas_removidas == {"x": {"vazia": "100% nula/sentinela"}}


def test_classificador_drg_respeita_negacao():
    c = ClassificadorCancerDRG(Config(base_views="."))
    drg = pd.DataFrame({"dsc_drg_brasil": ["NEOPLASIAS RESPIRATÓRIAS COM CC", "NEOPLASIA DIGESTIVA",
                                           "DOENCAS DO FIGADO EXCETO NEOPLASIA", "BRONQUITE E ASMA"]})
    f = c.marcar(drg)
    assert f["cancer_pulmao"].tolist() == [True, False, False, False]
    assert f["cancer_colorretal"].tolist() == [False, True, False, False]


def test_detector_grupos():
    pac = pd.DataFrame({"cancer_pulmao": [True, True, False, False],
                        "primeiro_onco_data": pd.to_datetime(["2020-01-01", None, "2020-02-01", None]),
                        "primeiro_onco_evento": ["biopsia", None, "biopsia", None]})
    out = DetectorSentinela(["pulmao"]).aplicar(pac)
    assert out["grupo"].tolist() == ["cancer", "cancer_sem_data", "onco_sem_drg", "controle"]
    assert out["sentinela_data"].notna().tolist() == [True, False, False, False]


def test_layout_caminhos():
    l = LayoutSaida(Path("saida"))
    assert l.eventos_bucket(3) == Path("saida/eventos/bucket=03.parquet")
    assert l.marcador_mes("2020-01") == Path("saida/_staging/_meses/2020-01.json")
    assert LayoutSaida.bucket_de(35, 16) == 3


def test_qualidade_e_duplicatas(repo):
    c = repo.qualidade()["contagens"]
    assert c["dup_linhas_identicas"] == 1          # biópsia repetida na mesma linha
    assert c["dup_entre_competencias"] == 1        # biópsia refaturada em fevereiro
    assert c["descartado_paciente_invalido"] == 1  # id -1
    assert c["descartado_data_sentinela"] == 2     # 1900-01-01 e 9999-12-31
    assert c["descartado_fora_periodo"] == 0
    assert c["descartado_item_nao_clinico"] == 1   # seringa
    assert c["pessoa_linhas_colapsadas"] == 1
    assert c["pessoa_titularidade_ambigua"] == 1
    # nenhum evento duplicado sobrou
    ev = repo.eventos_de()
    assert not ev.duplicated(["id_pessoa", "data", "id_solic", "cod_prod_med"]).any()


def test_grupos_e_sentinela(repo):
    p = repo.pacientes().set_index("id_pessoa")
    assert p["grupo"].to_dict() == {1: "cancer", 2: "cancer", 3: "controle",
                                    4: "cancer_sem_data", 5: "onco_sem_drg", 6: "cancer_sem_data"}
    assert p.loc[1, "sentinela_data"] == pd.Timestamp("2020-01-10")
    assert p.loc[1, "sentinela_evento"] == "biopsia"
    assert p.loc[2, "sentinela_evento"] == "quimioterapia"   # MEDICAMENTO oncológico mantido
    assert p.loc[4, "tipo_cancer"] == "colorretal"
    assert p.loc[6, "n_eventos"] == 0
    assert p.loc[1, "n_comorbidades"] == 3 and p.loc[3, "n_comorbidades"] == 0     # programa não conta
    assert p.loc[2, "comorbidades"] == "Hipertensão não complicada"
    assert repo.qualidade()["contagens"]["comorbidades_linhas_sem_comorbidade"] == 2
    assert p.loc[2, "cidade"] == "CONTAGEM"                  # endereco.id_pessoa era float
    assert pd.isna(p.loc[2, "dias_internacao_total"])        # -1 virou nulo
    assert p.loc[1, "idade_no_sentinela"] == 68       # anos completos; carteirinha mais recente


def test_trajetoria_de_um_paciente(repo):
    t = repo.trajetoria(1)
    assert t.eventos["data"].is_monotonic_increasing
    assert t.eventos["rotulo"].tolist() == ["consulta: pneumologia", "raio-x", "tomografia", "biopsia"]
    rel = t.relativa()
    assert rel["mes_relativo_sentinela"].iloc[-1] == 0
    assert (rel["mes_relativo_sentinela"].iloc[:-1] < 0).all()
    assert set(repo.eventos_de([1, 2])["id_pessoa"]) == {1, 2}


def test_retomavel_e_regras(base, repo):
    # 2ª execução não reprocessa meses (marcadores existem) e chega no mesmo resultado
    antes = repo.pacientes()
    PipelineTrajetorias(base).executar()
    pd.testing.assert_frame_equal(antes, RepositorioTrajetorias(base.saida).pacientes())
    # mudar regra sem forcar=True é bloqueado
    base.tipos_evento = ("CONSULTA",)
    with pytest.raises(RuntimeError, match="regras mudaram"):
        PipelineTrajetorias(base).executar()
    PipelineTrajetorias(base).executar(forcar=True)
    man = json.loads((base.saida / "manifesto.json").read_text(encoding="utf-8"))
    assert man["config"]["tipos_evento"] == ["CONSULTA"]


def test_pasta_de_saida_por_variavel_de_ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAJETORIAS_PASTA", str(tmp_path / "trajetorias"))
    assert Config(base_views=tmp_path).saida == tmp_path / "trajetorias"


def test_eventos_so_com_colunas_padronizadas(repo):
    assert list(repo.eventos_paciente(1).columns) == COLUNAS_EVENTO


def test_detalhes_das_dimensoes(repo):
    pessoa = repo.detalhe("pessoa", 1)
    assert len(pessoa) == 2                                            # as 2 carteirinhas
    assert {"seq_individuo", "idade", "dsc_titularidade", "dat_exclusao_cliente"} <= set(pessoa.columns)
    end = repo.detalhe("endereco", 2)
    assert end["id_pessoa"].tolist() == [2] and end["nom_cidade"].tolist() == ["CONTAGEM"]
    assert len(repo.detalhe("drg", 6)) == 1                            # paciente só com DRG
    com = repo.detalhe("comorbidades", 2)                  # a view vira duas tabelas limpas
    assert list(com.columns) == ["id_pessoa", "data", "comorbidade", "classificacao"]
    assert com["comorbidade"].tolist() == ["Hipertensão não complicada"]
    assert repo.detalhe("programas", 2)["programa"].tolist() == ["UNIMEDBH"]
    assert repo.detalhe("pessoa", 999).empty


def test_um_paciente_por_linha_e_titularidade_explicita(repo):
    p = repo.pacientes()
    assert p["id_pessoa"].is_unique                       # joins não duplicam pacientes
    tit = p.set_index("id_pessoa")["titularidade"]
    assert tit[1] == "DEPENDENTE | TITULAR" and tit[2] == "TITULAR"


def test_rotulo_internacao_nao_pega_vida_diaria():
    r = Rotulador(Config(base_views="."))
    proc = pd.Series(["VISITA HOSPITALAR (PACIENTE INTERNADO)", "AVALIACAO CLINICA DIARIA ENTERAL",
                      "FISIO PATOLOGIAS OSTEOMIOARTICULARES COM DEPENDENCIA DE ATIVIDADES DA VIDA DIARIA",
                      "CURVA TENSIONAL DIARIA - BINOCULAR"])
    tipo = pd.Series(["HONORARIO", "HONORARIO", "SERVICO COMPLEMENTAR", "SERVICO COMPLEMENTAR"])
    assert r.rotular(proc, tipo, pd.Series(["GENERICA"] * 4)).tolist() == [
        "internacao", "internacao", "fisioterapia", "outros: servico complementar"]


def test_id_solic_menos_um_vira_nulo(repo):
    ev = repo.eventos_paciente(3)
    assert ev["id_solic"].isna().sum() == 2 and not (ev["id_solic"] == -1).any()


def test_tabelas_de_comorbidades_e_programas(repo):
    com = repo.detalhe("comorbidades", 1)
    assert com["comorbidade"].tolist() == ["Hipertensão não complicada", "Diabetes não complicada", "DPOC"]
    assert com["classificacao"].tolist() == ["OURO", "PRATA", "BRONZE"]
    has = repo.detalhe("programas", 1).iloc[0]                       # o JSON atributos aberto
    assert has["programa"] == "HAS" and has["cid"] == "I10" and has["lesao_orgao_alvo"] == "sim"
    assert has["categoria_lesao"] == "CARDIO" and has["data"] == pd.Timestamp("2019-08-05")
    assert has["outros"] == "Fonte: RCS"
    assert repo.qualidade()["contagens"]["detalhe_programas_linhas"] == 2


def test_programa_sem_processo_judicial():
    from trajetorias.construcao.comorbidades import ConstrutorComorbidades
    df = pd.DataFrame({"id_pessoa": [1], "codigo": ["UNIMEDBH"], "dsc_comorbidade": [None],
                       "atributos": ['{"ComLiminarAberta":"SIM","NumeroProcesso":"5161274-07"}']})
    outros = ConstrutorComorbidades().programas(df)["outros"].iloc[0]
    assert "5161274" not in outros and outros == "ComLiminarAberta: SIM"   # nº do processo não é gravado


def test_refazer_pacientes_sem_reprocessar_eventos(base, repo):
    """Simula um processamento no formato anterior e atualiza só pacientes e detalhes."""
    import shutil
    antes = repo.pacientes().drop(columns="idade_atual")
    eventos_antes = {a.name: a.stat().st_mtime for a in repo.layout.dir_eventos.glob("*.parquet")}
    for arq in (repo.layout.manifesto, repo.layout.regras):          # formato antigo
        d = json.loads(arq.read_text(encoding="utf-8"))
        (d["config"] if "config" in d else d)["versao_formato"] = 4
        arq.write_text(json.dumps(d), encoding="utf-8")
    shutil.rmtree(repo.pasta / "detalhes" / "programas")

    man = PipelineTrajetorias(base).refazer_pacientes()
    assert man["config"]["versao_formato"] == 5 and man["n_eventos"] == repo.manifesto["n_eventos"]
    novo = RepositorioTrajetorias(base.saida)
    pd.testing.assert_frame_equal(antes, novo.pacientes().drop(columns="idade_atual"))
    assert novo.detalhe("programas", 1)["programa"].tolist() == ["HAS"]
    assert {a.name: a.stat().st_mtime for a in novo.layout.dir_eventos.glob("*.parquet")} == eventos_antes
    assert novo.qualidade()["contagens"]["descartado_item_nao_clinico"] == 1   # contadores dos eventos mantidos

    base.tipos_evento = ("CONSULTA",)                                 # regra dos eventos mudou: exige --forcar
    with pytest.raises(RuntimeError, match="forcar"):
        PipelineTrajetorias(base).refazer_pacientes()

