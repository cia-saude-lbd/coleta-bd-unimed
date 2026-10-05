"""Base sintética mínima no MESMO formato das views baixadas, com um caso de cada:

paciente 1  pulmão (DRG) + biópsia em 2020-01-10 -> grupo cancer; tem linha duplicada,
            evento repetido em 2 competências e item de material (descartado)
paciente 2  pulmão (DRG) + quimioterapia (MEDICAMENTO oncológico) -> cancer
paciente 3  sem DRG de câncer, sem oncológico                    -> controle; tem itens de
            internação (ATENDIMENTO HOSPITALAR) e 2 exames sem id_solic (-1)
paciente 4  colorretal (DRG), sem evento oncológico               -> cancer_sem_data
paciente 5  biópsia, mas DRG negado ("EXCETO NEOPLASIA")          -> onco_sem_drg
paciente 6  pulmão (DRG), sem nenhum evento                       -> cancer_sem_data, n_eventos 0
linhas com id -1, data 1900 e 9999                                -> descartadas
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trajetorias.config.config import Config  # noqa: E402
from trajetorias.consulta.repositorio import RepositorioTrajetorias  # noqa: E402
from trajetorias.pipeline import PipelineTrajetorias  # noqa: E402


def _req(pid, data, cod, dsc, tipo, esp="GENERICA", solic=None,
         atend="DEMAIS ATENDIMENTOS AMBULATORIAIS"):
    return {"id_pessoa_cliente": pid, "id_solic": solic or hash((pid, data, cod)) % 10**6,
            "dat_atendimento": f"{data} 00:00:00", "cod_prod_med": cod, "dsc_prod_med": dsc,
            "dsc_tipo_prod_med": tipo, "nom_especialidade_prestador_req": esp,
            "dsc_tipo_atendimento": atend, "vlr_unid_proced": 10.0,
            "id_pessoa_prestador_req": 99, "cod_tipo_registro": "P",
            "cod_cid": None, "dsc_cid": None,
            "dsc_tipo_local_atend": "CONSULTORIO", "qtd_tempo_cooperacao_mes_prest_req": -1}


def _gravar(df, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    df.to_parquet(pasta / "arquivo_sem_extensao", index=False)   # como o UNLOAD


@pytest.fixture
def base(tmp_path):
    v = tmp_path / "views"
    biopsia = ("40601110", "BIOPSIA PULMONAR", "SERVICO COMPLEMENTAR")
    jan = [
        _req(1, "2019-06-05", "10101012", "CONSULTA EM CONSULTORIO", "CONSULTA", "PNEUMOLOGIA"),
        _req(1, "2019-09-02", "40805026", "RX TORAX 2 INCIDENCIAS", "SERVICO COMPLEMENTAR"),
        _req(1, "2019-12-15", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR"),
        _req(1, "2020-01-10", *biopsia, solic=777),
        _req(1, "2020-01-10", *biopsia, solic=777),                       # linha idêntica
        _req(1, "2020-01-10", "70000001", "SERINGA DESCARTAVEL 10 ML", "MATERIAL"),
        _req(2, "2019-03-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(2, "2019-09-01", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR"),
        _req(2, "2020-01-20", "90000001", "CARBOPLATINA (QUIMIOTERAPIA)", "MEDICAMENTO"),
        _req(3, "2019-10-01", "10101012", "CONSULTA EM CONSULTORIO", "CONSULTA", "CARDIOLOGIA", solic=333),
        _req(3, "2019-10-01", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR",
             solic=333),
        *[_req(3, d, cod, dsc, tipo, solic=555, atend="ATENDIMENTO HOSPITALAR") for d, cod, dsc, tipo in [
            ("2019-10-05", "10102019", "VISITA HOSPITALAR (PACIENTE INTERNADO)", "HONORARIO"),
            ("2019-10-05", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR"),
            ("2019-10-07", "10102019", "VISITA HOSPITALAR (PACIENTE INTERNADO)", "HONORARIO"),
            ("2019-10-08", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR")]],
        _req(3, "2019-11-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR", solic=-1),
        _req(3, "2019-11-01", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR",
             solic=-1),
        _req(4, "2019-11-11", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR", atend="ATENDIMENTO EM PA"),
        _req(5, "2019-07-07", "40601110", "BIOPSIA DE PELE", "SERVICO COMPLEMENTAR"),
        _req(-1, "2019-07-07", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(3, "1900-01-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(3, "9999-12-31", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
    ]
    fev = [_req(1, "2020-01-10", *biopsia, solic=777)]                    # refaturado em fev
    _gravar(pd.DataFrame(jan), v / "requisitante" / "competencia_mes=2020-01")
    _gravar(pd.DataFrame(fev), v / "requisitante" / "competencia_mes=2020-02")

    _gravar(pd.DataFrame({
        "seq_individuo": [10, 11, 20, 30, 40, 50, 60], "id_pessoa": [1, 1, 2, 3, 4, 5, 6],
        "dat_inclusao_cliente": ["2010-01-01 00:00:00", "2018-01-01 00:00:00"] + ["2012-01-01 00:00:00"] * 5,
        "dat_exclusao_cliente": [None] * 7, "ind_cliente_assistencial": [1] * 7,
        "cod_tipo_produto": ["UNIPAR"] * 7, "idade": [60] * 7,
        "dat_nascimento": [f"19{50 + i}-05-01 00:00:00" for i in range(7)], "cod_tipo_sexo": ["M", "M", "F", "F", "M", "F", "M"],
        "dsc_titularidade": ["TITULAR", "DEPENDENTE"] + ["TITULAR"] * 5,   # 1: TITULAR e DEPENDENTE
    }), v / "pessoa")
    _gravar(pd.DataFrame({
        "id_pessoa": [1.0, 2.0, 3.0], "nom_cidade": ["BELO HORIZONTE", "CONTAGEM", "BETIM"],
        "cod_municipio_ibge": [3106200.0, 3118601.0, 3106705.0], "ind_endereco_ativo": ["S", "S", "S"],
    }), v / "endereco")
    _gravar(pd.DataFrame({
        "id_procedimento_drg": [1, 2, 3, 4, 5],
        "id_pessoa": [1, 2, 4, 5, 6],
        "dsc_drg_brasil": ["NEOPLASIAS RESPIRATORIAS COM CC", "NEOPLASIAS RESPIRATORIAS SEM CC/MCC",
                           "NEOPLASIA DIGESTIVA COM CC", "DOENCAS DO FIGADO EXCETO NEOPLASIA COM CC",
                           "NEOPLASIAS RESPIRATORIAS COM MCC"],
        "dsc_drg_refinado": [None] * 5,
        "qtd_dias_permanencia_real": [5.0, -1.0, 3.0, 2.0, 7.0],
    }), v / "drg")
    # Como a view real: comorbidades (origem RCS) e programas de cuidado (origem CUIDADO, sem
    # comorbidade). Paciente 1 (sentinela 2020-01-10): 2 comorbidades antes e 1 depois + 1 programa.
    nsa = "NAO SE APLICA"
    rcs = lambda i, d, dt, cl: (i, nsa, nsa, None, f"{dt} 00:00:00", d, cl, "RCS")           # noqa: E731
    cuidado = lambda i, cod, attr='{"ParticipaAD":"NÃO"}': (i, cod, attr, "2026-09-17 11:24:35",  # noqa: E731
                                                              nsa, nsa, nsa, "CUIDADO")
    partes = {"00": [],
              "01": [rcs(1, "Hipertensão não complicada", "2018-03-01", "OURO"),
                     rcs(1, "Diabetes não complicada", "2019-11-20", "PRATA"),
                     rcs(1, "DPOC", "2020-03-01", "BRONZE"),
                     cuidado(1, "HAS", '{"Categoria":"CARDIO","ComLesao":"true","DatAtendimento":"2019-08-05",'
                                       '"DataLesao":"2019-09-01","Fonte":"RCS","Identificador":"I10"}')],
              "02": [rcs(2, "Hipertensão não complicada", "2017-06-01", "OURO"), cuidado(2, "UNIMEDBH")]}
    colunas = ["id_pessoa", "codigo", "atributos", "data_atualizacao", "dat_evento", "dsc_comorbidade",
               "dsc_classificacao", "dsc_origem"]
    for k, linhas in partes.items():
        df = pd.DataFrame(linhas, columns=colunas).astype({"id_pessoa": "int64"})
        df["data_atualizacao"] = pd.to_datetime(df["data_atualizacao"])
        _gravar(df, v / "comorbidades" / f"parte={k}")

    return Config(base_views=v, saida=tmp_path / "saida", data_inicio="2015-01-01",
                  data_fim="2025-12-31", n_buckets=4)


@pytest.fixture
def repo(base):
    PipelineTrajetorias(base).executar()
    return RepositorioTrajetorias(base.saida)
