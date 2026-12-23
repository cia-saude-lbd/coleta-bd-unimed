"""Base sintética mínima no MESMO formato das views baixadas, com um caso de cada:

paciente 1  pulmão (DRG) + biópsia em 2020-01-10 -> grupo cancer_com_sentinela; tem uma linha duplicada, um evento
            repetido em 2 competências e um item de material (descartado). A biópsia tem CID C34.9 no
            mesmo dia: fonte drg+cid, o sentinela continua sendo a biópsia (empate)
paciente 2  pulmão (DRG) + quimioterapia (MEDICAMENTO oncológico) -> cancer
paciente 3  sem DRG de câncer, nada oncológico                  -> sem_sinal_cancer; tem itens de internação
            (ATENDIMENTO HOSPITALAR) e 2 exames sem id_solic (-1)
paciente 4  colorretal (DRG), sem evento oncológico             -> cancer_sem_sentinela
paciente 5  biópsia, mas DRG negado ("EXCETO NEOPLASIA")         -> onco_sem_diagnostico; CID C78.0
            (metástase pulmonar): só "outro câncer", não pulmão
paciente 6  pulmão (DRG), nenhum evento                         -> cancer_sem_sentinela, n_eventos 0
paciente 7  só CID D07.5 (próstata in situ) no executante, sem DRG nem evento clínico
            -> cancer (fonte cid), sentinela pelo CID em 2019-05-02
a view requisitante é também a de custo (todos os itens; material e medicamento sem valor, como nos
            dados reais). view executante: só lida para o CID (paciente 7). view recebedor: só lida pelo
            impact (a instituição: hospital 500, laboratórios 600 e 700; um estorno e uma linha idêntica)
linhas com id -1, data 1900 e 9999                              -> descartadas
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trajectories.domains.clinical.pipeline import ClinicalPipeline  # noqa: E402
from trajectories.config.config import Config  # noqa: E402
from trajectories.core.query.repository import TrajectoryRepository  # noqa: E402


HOSP = "INTERNACAO EM HOSPITAL"


def _req(pid, date, cod, dsc, kind, spec="GENERICA", request=None,
         care="DEMAIS ATENDIMENTOS AMBULATORIAIS", cid="NI", value=10.0, local="CONSULTORIO", provider=99):
    return {"id_pessoa_cliente": pid, "id_solic": request or hash((pid, date, cod)) % 10**6,
            "dat_atendimento": f"{date} 00:00:00", "cod_prod_med": cod, "dsc_prod_med": dsc,
            "dsc_tipo_prod_med": kind, "nom_especialidade_prestador_req": spec,
            "dsc_tipo_atendimento": care, "vlr_unid_proced": value,
            "id_pessoa_prestador_req": provider, "cod_tipo_registro": "P",
            "cod_cid": None, "dsc_cid": None, "id_diag_cid": cid,
            "dsc_tipo_local_atend": local, "qtd_tempo_cooperacao_mes_prest_req": -1}


def _exec(pid, date, cod, dsc, kind, qty=1.0, value=10.0, cid="NI", chemo="N", adjuvant="N",
          record="P", request=None, urgent="N", spec="GENERICA"):
    return {"id_pessoa_cliente": pid, "id_solic": request or hash((pid, date, cod, "e")) % 10**6,
            "dat_atendimento": f"{date} 00:00:00", "cod_prod_med": cod, "dsc_prod_med": dsc,
            "dsc_tipo_prod_med": kind, "qtd_producao_item": qty, "vlr_unid_proced": value,
            "ind_urgencia_emergencia": urgent, "dsc_tipo_atendimento": "DEMAIS ATENDIMENTOS AMBULATORIAIS",
            "dsc_tipo_local_atend": "AMBULATORIO", "cod_tipo_registro": record, "id_diag_cid": cid,
            "cod_cid": None, "id_pessoa_prestador": 88, "nom_especialidade_prestador": spec,
            "dsc_tipo_prestador": "HOSPITAL", "ind_quimioterapico": chemo, "ind_adjuvante": adjuvant}


def _receb(pid, date, cod, dsc, kind, provider, provider_type, qty=1.0, value=10.0, local="AMBULATORIO",
           request=None):
    return {"id_pessoa_cliente": pid, "id_solic": request or hash((pid, date, cod, "r")) % 10**6,
            "dat_atendimento": f"{date} 00:00:00", "cod_prod_med": cod, "dsc_prod_med": dsc,
            "dsc_tipo_prod_med": kind, "qtd_producao_item": qty, "vlr_unid_proced": value,
            "cod_tipo_registro": "P", "dsc_tipo_local_atend": local, "id_pessoa_prestador_receb": provider,
            "nom_especialidade_prestador_receb": "GENERICA", "dsc_tipo_prestador_receb": provider_type}


def _write(df, folder):
    folder.mkdir(parents=True, exist_ok=True)
    df.to_parquet(folder / "arquivo_sem_extensao", index=False)   # como o UNLOAD


def sample_imputation_inputs(cfg, request):
    """A executante e a tabela de preços da imputação de exemplo (depois do `cost process` de base_cost;
    request = o id_solic da carboplatina do paciente 2). Carboplatina: 3 linhas na executante (2 + 1 - 1 de
    estorno = 2 unidades); seringa (paciente 1): sem solicitação na executante, fica fora; filgrastim: só na
    executante."""
    views = cfg.views_base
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
    prices = cfg.output / "precos_publicos"
    prices.mkdir(parents=True)
    pd.DataFrame({"cod_prod_med": ["90000001", "70000001", "90000002"],
                  "tipo": ["MEDICAMENTO", "MATERIAL", "MEDICAMENTO"],
                  "procedimento": ["CARBOPLATINA (QUIMIOTERAPIA)", "SERINGA DESCARTAVEL 10 ML", "FILGRASTIM 300MCG"],
                  "fonte": ["cmed_nome", "bps", "cmed_registro"],
                  "medida": ["1 UNIDADE"] * 3,
                  "preco_tabela": [100.0, 2.5, 50.0]}).to_parquet(prices / "precos_por_codigo.parquet", index=False)


@pytest.fixture
def base(tmp_path):
    v = tmp_path / "views"
    biopsy = ("40601110", "BIOPSIA PULMONAR", "SERVICO COMPLEMENTAR")
    cid_lung = dict(cid="C34.9")
    jan = [
        _req(1, "2019-06-05", "10101012", "CONSULTA EM CONSULTORIO", "CONSULTA", "PNEUMOLOGIA"),
        _req(1, "2019-09-02", "40805026", "RX TORAX 2 INCIDENCIAS", "SERVICO COMPLEMENTAR"),
        _req(1, "2019-12-15", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR"),
        _req(1, "2020-01-10", *biopsy, request=777, local=HOSP, **cid_lung),
        _req(1, "2020-01-10", *biopsy, request=777, local=HOSP, **cid_lung),   # linha idêntica
        _req(1, "2020-01-10", "70000001", "SERINGA DESCARTAVEL 10 ML", "MATERIAL", value=-1),   # sem valor
        _req(2, "2019-03-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(2, "2019-09-01", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR", provider=-1),
        _req(2, "2020-01-20", "90000001", "CARBOPLATINA (QUIMIOTERAPIA)", "MEDICAMENTO", value=-1),
        _req(3, "2019-10-01", "10101012", "CONSULTA EM CONSULTORIO", "CONSULTA", "CARDIOLOGIA", request=333),
        _req(3, "2019-10-01", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR",
             request=333),
        *[_req(3, d, cod, dsc, tipo, request=555, care="ATENDIMENTO HOSPITALAR", local=HOSP)
          for d, cod, dsc, tipo in [
            ("2019-10-05", "10102019", "VISITA HOSPITALAR (PACIENTE INTERNADO)", "HONORARIO"),
            ("2019-10-05", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR"),
            ("2019-10-07", "10102019", "VISITA HOSPITALAR (PACIENTE INTERNADO)", "HONORARIO"),
            ("2019-10-08", "41001060", "TOMOGRAFIA DE TORAX", "SERVICO COMPLEMENTAR")]],
        _req(3, "2019-11-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR", request=-1, local=HOSP),
        _req(3, "2019-11-01", "40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR",
             request=-1, local=HOSP),
        _req(4, "2019-11-11", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR", care="ATENDIMENTO EM PA",
             provider=77),
        _req(5, "2019-07-07", "40601110", "BIOPSIA DE PELE", "SERVICO COMPLEMENTAR", cid="C780"),
        _req(-1, "2019-07-07", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(3, "1900-01-01", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
        _req(3, "9999-12-31", "40302040", "GLICOSE", "SERVICO COMPLEMENTAR"),
    ]
    fev = [_req(1, "2020-01-10", *biopsy, request=777, local=HOSP, **cid_lung)]      # refaturada em fev
    _write(pd.DataFrame(jan), v / "requisitante" / "competencia_mes=2020-01")
    _write(pd.DataFrame(fev), v / "requisitante" / "competencia_mes=2020-02")

    blood_count = ("40304361", "HEMOGRAMA COM CONTAGEM DE PLAQUETAS", "SERVICO COMPLEMENTAR")
    executante = [
        _exec(1, "2020-01-10", *biopsy, qty=1, value=150.0, cid="C349"),
        _exec(1, "2020-01-12", "60000001", "DIARIA DE APARTAMENTO", "DIARIA", qty=3, value=-1),
        _exec(2, "2020-01-20", "90000001", "CARBOPLATINA 450MG", "MEDICAMENTO", qty=2, value=-1, chemo="S"),
        _exec(2, "2020-01-20", "90000002", "FILGRASTIM 300MCG", "MEDICAMENTO", qty=1, value=-1, adjuvant="S"),
        _exec(2, "2020-01-21", *blood_count, qty=1, value=7.22),
        _exec(2, "2020-01-21", *blood_count, qty=1, value=7.22),                       # linha idêntica
        _exec(2, "2020-01-22", *blood_count, qty=-1, value=7.22, record="CE"),       # estorno
        _exec(7, "2019-05-02", "10101012", "CONSULTA EM CONSULTORIO", "CONSULTA", qty=1, value=100.0,
              cid="D075", spec="UROLOGIA"),
        _exec(-1, "2020-01-05", *blood_count),                                       # sem paciente
    ]
    _write(pd.DataFrame(executante), v / "executante" / "competencia_mes=2020-01")

    # recebedor (a instituição, PP2): só lido pelo impact
    recebedor = [
        _receb(1, "2020-01-10", *biopsy, provider=500, provider_type="HOSPITAL", value=150.0, local=HOSP),
        _receb(1, "2020-01-10", "70000001", "SERINGA DESCARTAVEL 10 ML", "MATERIAL", 500, "HOSPITAL",
               value=-1),                                                                  # sem valor
        _receb(2, "2020-01-21", *blood_count, provider=600, provider_type="LABORATORIO", qty=2, value=7.0),
        _receb(2, "2020-01-22", *blood_count, provider=600, provider_type="LABORATORIO", qty=-1, value=7.0),
        _receb(3, "2020-01-21", *blood_count, provider=600, provider_type="LABORATORIO"),   # sem câncer
        _receb(4, "2020-01-15", *blood_count, provider=700, provider_type="LABORATORIO", request=444),
        _receb(4, "2020-01-15", *blood_count, provider=700, provider_type="LABORATORIO", request=444),
    ]
    _write(pd.DataFrame(recebedor), v / "recebedor" / "competencia_mes=2020-01")

    _write(pd.DataFrame({
        "seq_individuo": [10, 11, 20, 30, 40, 50, 60], "id_pessoa": [1, 1, 2, 3, 4, 5, 6],
        "dat_inclusao_cliente": ["2010-01-01 00:00:00", "2018-01-01 00:00:00"] + ["2012-01-01 00:00:00"] * 5,
        "dat_exclusao_cliente": [None] * 7, "ind_cliente_assistencial": [1] * 7,
        "cod_tipo_produto": ["UNIPAR"] * 7, "idade": [60] * 7,
        "dat_nascimento": [f"19{50 + i}-05-01 00:00:00" for i in range(7)], "cod_tipo_sexo": ["M", "M", "F", "F", "M", "F", "M"],
        "dsc_titularidade": ["TITULAR", "DEPENDENTE"] + ["TITULAR"] * 5,   # 1: TITULAR e DEPENDENTE
    }), v / "pessoa")
    _write(pd.DataFrame({
        "id_pessoa": [1.0, 2.0, 3.0], "nom_cidade": ["BELO HORIZONTE", "CONTAGEM", "BETIM"],
        "cod_municipio_ibge": [3106200.0, 3118601.0, 3106705.0], "ind_endereco_ativo": ["S", "S", "S"],
    }), v / "endereco")                    # baixada, mas ignorada (fora da previsão)
    _write(pd.DataFrame({
        "id_procedimento_drg": [1, 2, 3, 4, 5, 6],
        "id_pessoa": [1, 2, 4, 5, 6, 8],                  # 8: internação não oncológica, sem eventos
        "dsc_drg_brasil": ["NEOPLASIAS RESPIRATORIAS COM CC", "NEOPLASIAS RESPIRATORIAS SEM CC/MCC",
                           "NEOPLASIA DIGESTIVA COM CC", "DOENCAS DO FIGADO EXCETO NEOPLASIA COM CC",
                           "NEOPLASIAS RESPIRATORIAS COM MCC", "BRONQUITE E ASMA"],
        "dsc_drg_refinado": [None] * 6,
        "qtd_dias_permanencia_real": [5.0, -1.0, 3.0, 2.0, 7.0, 4.0],
    }), v / "drg")
    # Como a view real: comorbidades (origem RCS) e programas de cuidado (origem CUIDADO, sem
    # comorbidade). Paciente 1 (sentinela 2020-01-10): 2 comorbidades antes e 1 depois + 1 programa.
    nsa = "NAO SE APLICA"
    rcs = lambda i, d, dt, cl: (i, nsa, nsa, None, f"{dt} 00:00:00", d, cl, "RCS")           # noqa: E731
    care_program = lambda i, cod, attr='{"ParticipaAD":"NÃO"}': (i, cod, attr, "2026-09-17 11:24:35",  # noqa: E731
                                                              nsa, nsa, nsa, "CUIDADO")
    parts = {"00": [],
              "01": [rcs(1, "Hipertensão não complicada", "2018-03-01", "OURO"),
                     rcs(1, "Diabetes não complicada", "2019-11-20", "PRATA"),
                     rcs(1, "DPOC", "2020-03-01", "BRONZE"),
                     care_program(1, "HAS", '{"Categoria":"CARDIO","ComLesao":"true","DatAtendimento":"2019-08-05",'
                                       '"DataLesao":"2019-09-01","Fonte":"RCS","Identificador":"I10"}')],
              "02": [rcs(2, "Hipertensão não complicada", "2017-06-01", "OURO"), care_program(2, "UNIMEDBH")]}
    columns = ["id_pessoa", "codigo", "atributos", "data_atualizacao", "dat_evento", "dsc_comorbidade",
               "dsc_classificacao", "dsc_origem"]
    for k, rows in parts.items():
        df = pd.DataFrame(rows, columns=columns).astype({"id_pessoa": "int64"})
        df["data_atualizacao"] = pd.to_datetime(df["data_atualizacao"])
        _write(df, v / "comorbidades" / f"parte={k}")

    return Config("clinical", views_base=v, output=tmp_path / "saida", start_date="2015-01-01",
                  end_date="2025-12-31", n_buckets=4)


@pytest.fixture
def repo(base):
    ClinicalPipeline(base).run()
    return TrajectoryRepository(base.output)


@pytest.fixture
def base_cost(base):
    """Mesmas views; processamento de custo (executante -> procedimentos) em outra pasta. Sem inflação
    (custo = valor de tabela): os testes conferem os valores da view; a inflação tem os testes dela."""
    return Config("cost", views_base=base.views_base, output=base.output.parent / "saida_custo",
                  start_date="2015-01-01", end_date="2025-12-31", n_buckets=4, inflation_index=None)
