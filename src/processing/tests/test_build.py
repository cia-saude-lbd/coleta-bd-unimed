"""Construção: peças isoladas (rótulos, limpeza, sentinela) e o pipeline completo."""
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from trajectories.domains.clinical.pipeline import ClinicalPipeline
from trajectories.config.config import Config
from trajectories.config.storage import EVENT_COLUMNS, FORMAT_VERSION, OutputLayout
from trajectories.core.build.cancer import CidCancerClassifier, DrgCancerClassifier, SentinelDetector
from trajectories.core.build.comorbidities import ComorbidityBuilder
from trajectories.core.build.quality import QualityReport, clear_placeholders, norm_text, useless_columns
from trajectories.core.build.rows import Labeler
from trajectories.core.query.repository import TrajectoryRepository


def test_labeler():
    r = Labeler(Config(views_base="."))
    proc = pd.Series(["GLICOSE", "HEMOGRAMA COM PLAQUETAS", "CONSULTA EM CONSULTORIO",
                      "CONSULTA EM CONSULTORIO", "CULTURA, URINA", "ALGO DESCONHECIDO", None])
    kind = pd.Series(["SERVICO COMPLEMENTAR"] * 2 + ["CONSULTA"] * 2 + ["SERVICO COMPLEMENTAR"] * 3)
    spec = pd.Series(["GENERICA", "GENERICA", "CARDIOLOGIA", "NAO INFORMADO", "GENERICA", "GENERICA", None])
    assert r.label(proc, kind, spec).tolist() == [
        "glicemia", "hemograma", "consulta: cardiologia", "consulta", "cultura",
        "outros: servico complementar", "outros: servico complementar"]
    onco = r.oncological(pd.Series(["BIOPSIA DE PELE", "GLICOSE", "GLICOSE"]),
                         pd.Series(["GENERICA", "GENERICA", "ONCOLOGIA CLINICA"]))
    assert onco.tolist() == [True, False, True]


def test_oncological_false_positives():
    """Casos reais da amostra que a regra pegava por engano (e os que ela deve continuar pegando)."""
    r = Labeler(Config(views_base="."))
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
    kind = pd.Series(["SERVICO COMPLEMENTAR"] * 5 + ["MEDICAMENTO"] + ["SERVICO COMPLEMENTAR"] * 2)
    spec = pd.Series(["GENERICA"] * len(proc))
    assert r.oncological(proc, spec).tolist() == [False, False, False, True, True, True, False, False]
    assert r.label(proc, kind, spec).tolist() == [
        "cultura", "colonoscopia", "endoscopia", "biopsia", "quimioterapia", "quimioterapia",
        "hemoterapia", "coagulacao"]


def test_norm_text_removes_accents_and_case():
    assert norm_text(pd.Series([" Neoplasias Respiratórias ", None])).tolist() == ["NEOPLASIAS RESPIRATORIAS", ""]


def test_clear_placeholders():
    df = pd.DataFrame({"txt": ["NAO INFORMADO", "ok", " "], "data": ["1900-01-01 00:00:00", "2020-01-01", "9999-12-31"],
                       "dias": [-1.0, 3.0, 2.0], "id": [-1, 2, 3]})
    out = clear_placeholders(df, minus_one_numeric=("dias",))
    assert out["txt"].isna().tolist() == [True, False, True]
    assert out["data"].isna().tolist() == [True, False, True]
    assert out["dias"].isna().tolist() == [True, False, False]
    assert out["id"].tolist() == [-1, 2, 3]           # a chave não é mexida


def test_useless_columns():
    df = pd.DataFrame({"id": [1, 2], "vazia": [None, None], "const": ["A", "A"], "boa": [1, 2]})
    assert useless_columns(df, keep=("id",)) == {"vazia": "100% nula/sentinela", "const": "constante ('A')"}


def test_report_drops_and_records():
    report = QualityReport()
    df = report.drop_columns("x", pd.DataFrame({"id": [1, 2], "vazia": [None, None]}), keep=("id",))
    assert list(df.columns) == ["id"] and report.removed_columns == {"x": {"vazia": "100% nula/sentinela"}}


def test_drg_classifier_respects_negation():
    c = DrgCancerClassifier(Config(views_base="."))
    drg = pd.DataFrame({"dsc_drg_brasil": ["NEOPLASIAS RESPIRATÓRIAS COM CC", "NEOPLASIA DIGESTIVA",
                                           "DOENCAS DO FIGADO EXCETO NEOPLASIA", "BRONQUITE E ASMA"]})
    f = c.flag(drg)
    assert f["drg_pulmao"].tolist() == [True, False, False, False]
    assert f["drg_colorretal"].tolist() == [False, True, False, False]


def test_detector_groups():
    pat = pd.DataFrame({"drg_pulmao": [True, True, False, False],
                        "primeiro_onco_data": pd.to_datetime(["2020-01-01", None, "2020-02-01", None]),
                        "primeiro_onco_evento": ["biopsia", None, "biopsia", None]})
    out = SentinelDetector(["pulmao"]).apply(pat)
    assert out["grupo"].tolist() == ["cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"]
    assert out["sentinela_data"].notna().tolist() == [True, False, False, False]


def test_layout_paths():
    layout = OutputLayout(Path("saida"))
    assert layout.items_bucket(3) == Path("saida/eventos/bucket=03.parquet")
    assert layout.month_marker("2020-01") == Path("saida/_staging/_meses/2020-01.json")
    assert OutputLayout.bucket_of(35, 16) == 3


def test_config_one_class_for_both_processings(tmp_path):
    clinical, cost = Config(views_base=tmp_path), Config("cost", views_base=tmp_path)
    assert (clinical.items_name, clinical.view_items, clinical.item_types) == (
        "eventos", "requisitante", ("CONSULTA", "SERVICO COMPLEMENTAR", "HONORARIO"))
    assert (cost.items_name, cost.view_items, cost.item_types) == ("procedimentos", "requisitante", ())
    # as regras são gravadas com as chaves da primeira versão: mesmas regras, mesma assinatura
    assert "tipos_evento" in clinical.rules_dict() and "tipos_item" in cost.rules_dict()
    assert {"data_inicio", "canceres_drg", "versao_formato"} <= set(clinical.to_json())


def test_quality_and_duplicates(repo):
    c = repo.quality()["contagens"]
    assert c["dup_linhas_identicas"] == 1          # biópsia repetida na mesma linha
    assert c["dup_entre_competencias"] == 1        # biópsia refaturada em fevereiro
    assert c["descartado_paciente_invalido"] == 1  # id -1
    assert c["descartado_data_sentinela"] == 2     # 1900-01-01 e 9999-12-31
    assert c["descartado_fora_periodo"] == 0
    assert c["descartado_item_nao_clinico"] == 1   # seringa
    assert c["pessoa_linhas_colapsadas"] == 1
    assert c["pessoa_titularidade_ambigua"] == 1
    # não sobra evento duplicado
    ev = repo.items_of()
    assert not ev.duplicated(["id_pessoa", "data", "id_solic", "cod_prod_med"]).any()


def test_groups_and_sentinel(repo):
    p = repo.patients().set_index("id_pessoa")
    assert p["grupo"].to_dict() == {1: "cancer_com_sentinela", 2: "cancer_com_sentinela", 3: "sem_sinal_cancer",
                                    4: "cancer_sem_sentinela", 5: "onco_sem_diagnostico", 6: "cancer_sem_sentinela",
                                    7: "cancer_com_sentinela"}                       # 7: só CID
    assert p.loc[1, "sentinela_data"] == pd.Timestamp("2020-01-10")
    assert p.loc[1, "sentinela_evento"] == "biopsia"
    assert p.loc[2, "sentinela_evento"] == "quimioterapia"   # MEDICAMENTO oncológico mantido
    assert p.loc[4, "tipo_cancer"] == "colorretal"
    assert p.loc[6, "n_eventos"] == 0
    assert p.loc[1, "n_comorbidades"] == 3 and p.loc[3, "n_comorbidades"] == 0     # programa não conta
    assert p.loc[2, "comorbidades"] == "Hipertensão não complicada"
    assert repo.quality()["contagens"]["comorbidades_linhas_sem_comorbidade"] == 2
    assert not {"cidade", "cod_municipio_ibge"} & set(p.columns)    # endereço fora da previsão
    assert pd.isna(p.loc[2, "dias_internacao_total"])        # -1 virou nulo
    assert p.loc[1, "idade_no_sentinela"] == 68       # anos completos; carteirinha mais recente


def test_trajectory_of_one_patient(repo):
    t = repo.trajectory(1)
    assert t.items["data"].is_monotonic_increasing
    assert t.items["rotulo"].tolist() == ["consulta: pneumologia", "raio-x", "tomografia", "biopsia"]
    rel = t.relative_items()
    assert rel["mes_relativo_sentinela"].iloc[-1] == 0
    assert (rel["mes_relativo_sentinela"].iloc[:-1] < 0).all()
    assert set(repo.items_of([1, 2])["id_pessoa"]) == {1, 2}


def test_resumable_and_rules(base, repo):
    # a 2ª execução não reprocessa meses (os marcadores existem) e chega ao mesmo resultado
    before = repo.patients()
    ClinicalPipeline(base).run()
    pd.testing.assert_frame_equal(before, TrajectoryRepository(base.output).patients())
    # mudar uma regra sem force=True é bloqueado
    base.item_types = ("CONSULTA",)
    with pytest.raises(RuntimeError, match="rules changed"):
        ClinicalPipeline(base).run()
    ClinicalPipeline(base).run(force=True)
    man = json.loads((base.output / "manifesto.json").read_text(encoding="utf-8"))
    assert man["config"]["tipos_evento"] == ["CONSULTA"]


def test_output_folder_from_environment_variable(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAJETORIAS_PASTA", str(tmp_path / "trajetorias"))
    monkeypatch.setenv("CUSTOS_PASTA", str(tmp_path / "custos"))
    assert Config(views_base=tmp_path).output == tmp_path / "trajetorias"
    assert Config("cost", views_base=tmp_path).output == tmp_path / "custos"


def test_events_only_with_standard_columns(repo):
    assert list(repo.patient_items(1).columns) == EVENT_COLUMNS


def test_dimension_details(repo):
    person = repo.detail("pessoa", 1)
    assert len(person) == 2                                            # as 2 carteirinhas
    assert {"seq_individuo", "idade", "dsc_titularidade", "dat_exclusao_cliente"} <= set(person.columns)
    assert not (repo.folder / "detalhes" / "endereco").exists()       # a view endereco é ignorada
    assert len(repo.detail("drg", 6)) == 1                             # paciente só com DRG
    com = repo.detail("comorbidades", 2)                   # a view vira duas tabelas limpas
    assert list(com.columns) == ["id_pessoa", "data", "comorbidade", "classificacao"]
    assert com["comorbidade"].tolist() == ["Hipertensão não complicada"]
    assert repo.detail("programas", 2)["programa"].tolist() == ["UNIMEDBH"]
    assert repo.detail("pessoa", 999).empty


def test_one_patient_per_row_and_explicit_holder(repo):
    p = repo.patients()
    assert p["id_pessoa"].is_unique                       # joins não duplicam pacientes
    holder = p.set_index("id_pessoa")["titularidade"]
    assert holder[1] == "DEPENDENTE | TITULAR" and holder[2] == "TITULAR"


def test_hospitalization_label_does_not_catch_daily_life():
    r = Labeler(Config(views_base="."))
    proc = pd.Series(["VISITA HOSPITALAR (PACIENTE INTERNADO)", "AVALIACAO CLINICA DIARIA ENTERAL",
                      "FISIO PATOLOGIAS OSTEOMIOARTICULARES COM DEPENDENCIA DE ATIVIDADES DA VIDA DIARIA",
                      "CURVA TENSIONAL DIARIA - BINOCULAR"])
    kind = pd.Series(["HONORARIO", "HONORARIO", "SERVICO COMPLEMENTAR", "SERVICO COMPLEMENTAR"])
    assert r.label(proc, kind, pd.Series(["GENERICA"] * 4)).tolist() == [
        "internacao", "internacao", "fisioterapia", "outros: servico complementar"]


def test_labels_that_fell_into_others():
    """Casos reais de um bucket que caíam em "outros" (ou num grupo errado) antes das regras novas."""
    r = Labeler(Config(views_base="."))
    proc = pd.Series([
        "US ABDOME TOTAL (ABDOME SUPERIOR RINS BEXIGA AORTA VEIA CAVA INFERIOR E ADRENAIS)",
        "US ORGAOS SUPERFICIAIS (TIREOIDE OU ESCROTO OU PENIS OU CRANIO)",        # era tireoide
        "US APARELHO URINARIO RINS URETERES E BEXIGA",                            # era urina
        "PROCEDIMENTO DIAGNOSTICO EM PAINEL DE IMUNOISTOQUIMICA (DUAS A CINCO REACOES)",
        "PROCEDIMENTO DIAGNOSTICO EM PECA ANATOMICA OU CIRURGICA SIMPLES",
        "PROCEDIMENTO DIAGNOSTICO EM GRUPOS DE LINFONODOS, ESTRUTURAS VIZINHAS E MARGENS DE PECAS",
        "COLORACAO ESPECIAL POR COLORACAO",
        "PNEUMOCYSTI CARINII, PESQUISA POR COLORACAO ESPECIAL",                    # microbiologia
        "PET DEDICADO ONCOLOGICO COM DIRETRIZ DE UTILIZACAO ANS",
        "CINTILOGRAFIA DA TIREOIDE E/OU CAPTACAO (TECNECIO - 99M TC)",            # era tomografia
        "POLIPECTOMIA DE COLON (INDEPENDENTE DO NUMERO DE POLIPOS)",
        "POLIPECTOMIA DO ESOFAGO, ESTOMAGO OU DUODENO (INDEPENDENTE DO NUMERO DE POLIPOS)",
        "USO DE SALA",                                                            # "US" só como palavra
        "PROSTATA VESICULECTOMIA RADICAL LAPAROSCOPICA",                          # honorário sem regra
        "LINFADENECTOMIA PELVICA LAPAROSCOPICA",
        "MATERIAL SEM REGRA",
    ])
    kind = pd.Series(["SERVICO COMPLEMENTAR"] * 13 + ["HONORARIO"] * 2 + ["MATERIAL"])
    assert r.label(proc, kind, pd.Series(["GENERICA"] * len(proc))).tolist() == [
        "ultrassom", "ultrassom", "ultrassom", "anatomopatologico", "anatomopatologico", "anatomopatologico",
        "anatomopatologico", "outros: servico complementar", "medicina nuclear", "medicina nuclear",
        "colonoscopia", "endoscopia", "outros: servico complementar",
        "cirurgia e procedimentos", "cirurgia e procedimentos", "outros: material"]


def test_request_id_minus_one_becomes_null(repo):
    ev = repo.patient_items(3)
    assert ev["id_solic"].isna().sum() == 2 and not (ev["id_solic"] == -1).any()


def test_comorbidity_and_program_tables(repo):
    com = repo.detail("comorbidades", 1)
    assert com["comorbidade"].tolist() == ["Hipertensão não complicada", "Diabetes não complicada", "DPOC"]
    assert com["classificacao"].tolist() == ["OURO", "PRATA", "BRONZE"]
    has = repo.detail("programas", 1).iloc[0]                        # o JSON de atributos aberto
    assert has["programa"] == "HAS" and has["cid"] == "I10" and has["lesao_orgao_alvo"] == "sim"
    assert has["categoria_lesao"] == "CARDIO" and has["data"] == pd.Timestamp("2019-08-05")
    assert has["outros"] == "Fonte: RCS"
    assert repo.quality()["contagens"]["detalhe_programas_linhas"] == 2


def test_program_without_lawsuit_number():
    df = pd.DataFrame({"id_pessoa": [1], "codigo": ["UNIMEDBH"], "dsc_comorbidade": [None],
                       "atributos": ['{"ComLiminarAberta":"SIM","NumeroProcesso":"5161274-07"}']})
    others = ComorbidityBuilder().programs(df)["outros"].iloc[0]
    assert "5161274" not in others and others == "ComLiminarAberta: SIM"   # o número do processo não é gravado


def test_rebuild_patients_without_reprocessing_events(base, repo):
    """Simula um processamento no formato anterior e atualiza só pacientes e detalhes."""
    before = repo.patients().drop(columns="idade_atual")
    events_before = {f.name: f.stat().st_mtime for f in repo.layout.items_dir.glob("*.parquet")}
    for f in (repo.layout.manifest, repo.layout.rules):              # formato antigo
        d = json.loads(f.read_text(encoding="utf-8"))
        (d["config"] if "config" in d else d)["versao_formato"] = 4
        f.write_text(json.dumps(d), encoding="utf-8")
    shutil.rmtree(repo.folder / "detalhes" / "programas")

    man = ClinicalPipeline(base).rebuild_patients()
    assert man["config"]["versao_formato"] == FORMAT_VERSION and man["n_eventos"] == repo.manifest["n_eventos"]
    new = TrajectoryRepository(base.output)
    pd.testing.assert_frame_equal(before, new.patients().drop(columns="idade_atual"))
    assert new.detail("programas", 1)["programa"].tolist() == ["HAS"]
    assert {f.name: f.stat().st_mtime for f in new.layout.items_dir.glob("*.parquet")} == events_before
    assert new.quality()["contagens"]["descartado_item_nao_clinico"] == 1   # contadores de eventos mantidos

    base.item_types = ("CONSULTA",)                                   # a regra de eventos mudou: exige --force
    with pytest.raises(RuntimeError, match="--force"):
        ClinicalPipeline(base).rebuild_patients()


def test_cancer_by_cid_without_duplicating_drg_patients(repo):
    p = repo.patients().set_index("id_pessoa")
    # 1: DRG de pulmão + CID -> uma única linha, fonte drg+cid; empate de data fica com a biópsia
    assert p.loc[1, "fonte_cancer"] == "drg+cid" and p.loc[1, "tipo_cancer"] == "pulmao"
    assert p.loc[1, "sentinela_origem"] == "evento oncológico" and p.loc[1, "sentinela_evento"] == "biopsia"
    assert p.loc[1, "cid_codigo"] == "C349"
    # 7: só CID de próstata in situ (D07.5), no executante, sem DRG nem evento clínico
    assert p.loc[7, "fonte_cancer"] == "cid" and p.loc[7, "tipo_cancer"] == "prostata"
    assert p.loc[7, "sentinela_data"] == pd.Timestamp("2019-05-02") and p.loc[7, "sentinela_origem"] == "CID"
    assert p.loc[7, "sentinela_evento"] == "CID de câncer" and p.loc[7, "n_eventos"] == 0
    # 5: metástase pulmonar (C78.0) não é câncer de pulmão, só "outro câncer"
    assert p.loc[5, "grupo"] == "onco_sem_diagnostico" and bool(p.loc[5, "cid_outro_cancer"])
    assert pd.isna(p.loc[5, "tipo_cancer"])
    # 2 e 4: só DRG
    assert p.loc[2, "fonte_cancer"] == "drg" and p.loc[4, "fonte_cancer"] == "drg"
    assert repo.patients()["id_pessoa"].is_unique


def test_cid_classifier():
    c = CidCancerClassifier(Config(views_base="."))
    cids = pd.Series(["C34.9", "c340", "C61", "D07.5", "D400", "C18.7", "C20", "C21", "D01.3", "D37.5",
                      "D01.5", "C78.0", "C50.9", "D46.4", "D50", "I10", "NI", None])
    assert c.type(cids).fillna("-").tolist() == [
        "pulmao", "pulmao", "prostata", "prostata", "prostata", "colorretal", "colorretal", "colorretal",
        "colorretal", "colorretal", "outro", "outro", "outro", "outro", "-", "-", "-", "-"]


def test_base_only_adds_who_has_cancer_drg_or_cid(repo):
    """Regressão: drg_mais_frequente (texto) não pode trazer todo paciente com alguma internação."""
    p = repo.patients().set_index("id_pessoa")
    without_rows = set(p.index[p["n_eventos"] == 0])
    assert without_rows == {6, 7}                     # 6: DRG de pulmão; 7: CID de próstata


def test_clinical_has_no_value(repo):
    """Valor (R$) só existe no processamento de custo: nem nos eventos nem nos pacientes clínicos."""
    money = {"valor_unitario", "valor_total", "custo", "custo_total", "vlr_unid_proced"}
    assert not money & set(repo.items_of().columns)
    assert not money & set(repo.patients().columns)
    assert not money & set(repo.patient_items(1).columns)
