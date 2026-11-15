"""App clínico (Streamlit), rodado sem tela com AppTest. Os textos de UI verificados estão em português."""
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "clinical" / "interface" / "app.py")


def _open(repo, monkeypatch):
    monkeypatch.setenv("TRAJETORIAS_PASTA", str(repo.folder))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _metric(at, label):
    return next(m.value for m in at.metric if m.label == label)


def test_app_sankey(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any("3 pacientes" in m.value for m in at.markdown)        # 3 pacientes com sentinela (1 só por CID)
    assert len(at.get("plotly_chart")) >= 1


def test_app_patient_dashboard(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    # padrão: grupo "cancer_com_sentinela", o paciente mais ativo (id 1, 4 eventos)
    assert _metric(at, "Grupo") == "cancer_com_sentinela"
    assert _metric(at, "Eventos") == "4"
    assert _metric(at, "Sentinela") == "10/01/2020"
    assert any("de 4 · página 1 de 1" in c.value for c in at.caption)   # tabela paginada
    assert len(at.get("plotly_chart")) >= 2                              # Sankey + linhas

    at.text_input[0].set_value("2").run()                                # busca por id
    assert not at.exception, at.exception
    assert any("paciente 2" in c.value for c in at.caption)

    at.text_input[0].set_value("999").run()
    assert any("não está no processamento" in w.value for w in at.warning)


def test_app_without_cancer_shows_patient(repo, monkeypatch):
    """Sem paciente 'cancer_com_sentinela', o Sankey avisa e a aba Paciente continua funcionando."""
    p = repo.folder / "pacientes.parquet"
    pat = pd.read_parquet(p)
    pat["grupo"] = "sem_sinal_cancer"
    pat.to_parquet(p, index=False)
    at = _open(repo, monkeypatch)
    assert any("Nenhum paciente com sentinela" in w.value for w in at.warning)
    assert _metric(at, "Grupo") == "sem_sinal_cancer"


def test_app_patient_dates_in_separate_cards(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert _metric(at, "Primeiro evento") == "05/06/2019"
    assert _metric(at, "Último evento") == "10/01/2020"


def test_app_full_record(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    labels = [tab.label for tab in at.tabs]
    assert {"Eventos", "Resumo", "Cadastro (pessoa)", "Internações (DRG)",
            "Comorbidades"} <= set(labels)
    assert any("2 linha(s)" in c.value for c in at.caption)           # pessoa: 2 carteirinhas
    assert "Endereços" not in labels                                  # endereço fora da previsão


def test_app_hide_empty_columns(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    at.text_input[0].set_value("3").run()                    # sem_sinal_cancer: sem sentinela

    def events():                                             # a tabela de eventos da ficha
        return next(d.value for d in at.dataframe if {"data", "procedimento"} <= set(d.value.columns))

    assert "mes_relativo_sentinela" not in events().columns
    at.toggle[0].set_value(False).run()                       # desliga "Esconder colunas vazias"
    assert not at.exception, at.exception
    assert "mes_relativo_sentinela" in events().columns

    at.text_input[0].set_value("1").run()                    # paciente com sentinela: sempre mostrada
    assert "mes_relativo_sentinela" in events().columns


def test_app_renews_cache_when_reprocessed(repo, monkeypatch):
    """App aberto + processamento refeito: mostra os dados novos sem reiniciar."""
    at = _open(repo, monkeypatch)
    assert _metric(at, "Grupo") == "cancer_com_sentinela"
    p = repo.folder / "pacientes.parquet"
    pat = pd.read_parquet(p)
    pat["grupo"] = "sem_sinal_cancer"
    pat.to_parquet(p, index=False)
    man = repo.folder / "manifesto.json"
    os.utime(man, (time.time() + 5, time.time() + 5))     # como se o manifesto fosse regravado
    at.run()
    assert not at.exception, at.exception
    assert _metric(at, "Grupo") == "sem_sinal_cancer"


def test_app_reloads_edited_code(repo, monkeypatch):
    """Código do pacote editado com o app aberto: módulos e cache são renovados."""
    at = _open(repo, monkeypatch)
    old = sys.modules["trajectories.core.query.repository"]
    f = Path(old.__file__)
    t = time.time() + 10
    os.utime(f, (t, t))                                       # como se o arquivo fosse salvo
    at.run()
    assert not at.exception, at.exception
    assert sys.modules["trajectories.core.query.repository"] is not old


def test_app_data_cleaning(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert "Limpeza dos dados" in [tab.label for tab in at.tabs]
    assert _metric(at, "Eventos finais") == f"{repo.manifest['n_eventos']:,}"
    assert any("Item não clínico" in d.value.get("etapa", pd.Series(dtype=str)).tolist()
               for d in at.dataframe if "etapa" in d.value.columns)


def test_every_column_has_a_tooltip(repo):
    """Toda coluna que o app mostra tem descrição (cabeçalho com tooltip)."""
    from trajectories.domains.clinical.interface.dictionary import columns, description
    from trajectories.domains.clinical.query.cleaning import EventCleaning
    from trajectories.domains.clinical.query.sankey import SankeyAnalysis
    ids = repo.cohort("cancer_com_sentinela")
    cs = EventCleaning(repo.quality(), repo.manifest)
    tables = {
        "eventos": repo.trajectory(1).relative_items(),
        "pacientes": repo.patients(),
        **{v: repo.detail(v, 1) for v in ("pessoa", "drg", "comorbidades", "programas")},
        "funil": cs.funnel(), "grupos": cs.groups(),
        "ranking": SankeyAnalysis(repo.items_of(ids), repo.patients()).ranking(),
    }
    missing = {name: [c for c in t.columns if not description(c)] for name, t in tables.items()}
    assert not any(missing.values()), missing
    cfg = columns(tables["eventos"])
    assert cfg["data"]["type_config"]["format"] == "DD/MM/YYYY"            # datas formatadas
    assert "negativo = antes" in cfg["mes_relativo_sentinela"]["help"]


def test_app_records_without_id_pessoa(repo, monkeypatch):
    """O paciente já foi escolhido no topo: as fichas não repetem id_pessoa."""
    at = _open(repo, monkeypatch)
    tables = [d.value for d in at.dataframe]
    person = next(t for t in tables if "seq_individuo" in t.columns)
    assert len(person) == 2 and "id_pessoa" not in person.columns
    summary = next(t for t in tables if "campo" in t.columns)
    assert "id_pessoa" not in summary["campo"].tolist() and "grupo" in summary["campo"].tolist()
    assert not any("id_pessoa" in t.columns for t in tables)


def test_app_intro_and_groups_note(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert [tab.label for tab in at.tabs][0] == "Introdução"              # primeira aba
    text = " ".join(m.value for m in at.markdown)
    for group in ("cancer_com_sentinela", "cancer_sem_sentinela", "onco_sem_diagnostico", "sem_sinal_cancer"):
        assert f"`{group}`" in text
    assert "| `sem_sinal_cancer` | não | não | não | 1 (14,3%) |" in text          # contagem ao vivo
    assert any(e.label == "O que significa cada grupo?" for e in at.expander)
    group = next(s for s in at.selectbox if s.label == "Grupo")
    assert "onco_sem_diagnostico" in group.help


def test_intro_shows_the_processing_rules(repo, monkeypatch):
    """A introdução lista as regras gravadas no manifesto (não um texto que pode ficar desatualizado)."""
    from trajectories.domains.clinical.interface.intro import terms
    at = _open(repo, monkeypatch)
    text = " ".join(m.value for m in at.markdown)
    cfg = repo.manifest["config"]
    for key in ("padrao_oncologico", "excluir_oncologico", "especialidades_oncologicas", "excluir_drg"):
        for t in terms(cfg[key]):
            assert f"`{t}`" in text, (key, t)
    for kind in cfg["canceres_drg"]:
        assert f"| **{kind}** |" in text
    assert "`NEOPLASIA` e `RESPIRAT`" in text and "pulmao|colorretal" in text
    for kind in cfg["canceres_cid"]:
        assert f"| **{kind}** | C" in text                                # tabela de CID


def test_app_sankey_filter_per_period(repo, monkeypatch):
    """Uma caixa por período (o mais próximo primeiro); limpar uma ou todas."""
    at = _open(repo, monkeypatch)
    labels = [m.label for m in at.multiselect]
    assert labels[1:5] == ["0 a 3 meses antes", "3 a 6 meses antes",
                           "6 a 12 meses antes", "12 a 24 meses antes"]
    box = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert box.options == ["tomografia"]
    box.set_value(["tomografia"]).run()
    assert not at.exception, at.exception
    assert any("**1 pacientes** no filtro" in m.value for m in at.markdown)

    sent = next(s for s in at.selectbox if s.label == "Evento sentinela")  # escolha única
    assert sent.options == ["todos", "biopsia", "quimioterapia", "CID de câncer"]
    sent.set_value("quimioterapia").run()                             # paciente 2: ninguém tem os dois
    assert any("**0 pacientes** no filtro" in m.value for m in at.markdown)

    next(b for b in at.button if b.label == "Limpar filtros").click().run()
    assert any("**3 pacientes** no filtro" in m.value for m in at.markdown)
    assert all(m.value == [] for m in at.multiselect[1:5])
    assert next(s for s in at.selectbox if s.label == "Evento sentinela").value == "todos"

    titles = [m.value for m in at.markdown if m.value.startswith("**") and "meses antes**" in m.value]
    assert titles == ["**0 a 3 meses antes**", "**3 a 6 meses antes**", "**6 a 12 meses antes**",
                      "**12 a 24 meses antes**"]                          # 1 tabela por período
    tab = next(d.value for d in at.dataframe if list(d.value.columns) == ["rotulo", "categoria", "pacientes", "pct"])
    assert tab["rotulo"].tolist() == ["tomografia"]                       # 0 a 3 meses antes
    assert tab["categoria"].tolist() == ["exames de imagem"]


def test_app_sankey_several_filters_in_different_periods(repo, monkeypatch):
    """Regressão: o navegador guarda a seleção pelo texto da opção. Se o texto muda depois de
    filtrar (ex.: uma contagem no rótulo), a 2ª seleção derruba a 1ª. O texto tem que ser fixo."""
    at = _open(repo, monkeypatch)

    def boxes():
        return {m.label: m for m in at.multiselect[1:5]}

    before = {k: list(m.options) for k, m in boxes().items()}
    boxes()["0 a 3 meses antes"].set_value(["tomografia"]).run()
    assert {k: list(m.options) for k, m in boxes().items()} == before        # os textos não mudaram
    boxes()["3 a 6 meses antes"].set_value(before["3 a 6 meses antes"][:1]).run()
    assert not at.exception, at.exception
    assert {k: list(m.options) for k, m in boxes().items()} == before
    assert boxes()["0 a 3 meses antes"].value == ["tomografia"]            # o 1º filtro continua
    assert boxes()["3 a 6 meses antes"].value == before["3 a 6 meses antes"][:1]
    assert any("pacientes** no filtro" in m.value and "0 a 3 meses antes: tomografia" in m.value
               and "3 a 6 meses antes" in m.value for m in at.markdown)


def test_app_hide_events_from_sankey(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    box = next(m for m in at.multiselect if m.label == "Esconder eventos do Sankey")
    assert "Tira estes eventos" in box.help
    box.set_value(["tomografia"]).run()
    assert not at.exception, at.exception
    period = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert "tomografia" not in period.options                          # sumiu dos filtros também


def test_app_explains_grey_boxes_of_sankey(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any("**sem evento**" in c.value and "**demais eventos**" in c.value for c in at.caption)


def test_app_sankey_guide(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any(e.label == "Como usar e como ler o Sankey" for e in at.expander)
    text = " ".join(m.value for m in at.markdown)
    assert "#### Como é montado" in text and "#### Exemplo de uso" in text
    assert "veja **\"Como usar e como ler" in text                        # a introdução só aponta para ele


def test_app_trajectory_per_year(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    gran = next(s for s in at.selectbox if s.label == "Agrupar por")
    assert gran.options == ["dia", "semana", "mês", "ano"]               # rótulos mostrados ao usuário
    gran.set_value("year").run()
    assert not at.exception, at.exception
    assert any("Comorbidades: 3 registro(s)" in c.value for c in at.caption)


def test_app_trajectory_with_comorbidities(repo, monkeypatch):
    at = _open(repo, monkeypatch)                      # paciente 1: 3 comorbidades com data
    assert any("Comorbidades: 3 registro(s) de 3 comorbidade(s)" in c.value for c in at.caption)
    at.text_input[0].set_value("3").run()              # paciente 3: sem comorbidades
    assert not at.exception, at.exception
    assert any("Sem comorbidades registradas" in c.value for c in at.caption)


def test_app_comorbidities_tab_before_summary(repo, monkeypatch):
    at = _open(repo, monkeypatch)                        # paciente 1
    labels = [tab.label for tab in at.tabs]
    assert labels.index("Eventos") < labels.index("Comorbidades") < labels.index("Resumo")
    tables = [d.value for d in at.dataframe]
    assert any(list(t.columns[:3]) == ["data", "comorbidade", "classificacao"] for t in tables)
    assert any("programa" in t.columns and "cid" in t.columns for t in tables)


def test_app_summary_without_repeated_fields(repo, monkeypatch):
    at = _open(repo, monkeypatch)                                       # paciente 1: tem sentinela

    def fields():
        return next(d.value for d in at.dataframe if "campo" in d.value.columns)["campo"].tolist()

    c = fields()
    assert "sentinela_data" in c and "primeiro_onco_data" not in c        # iguais: fica o sentinela
    assert "sentinela_evento" in c and "primeiro_onco_evento" not in c
    assert "tipo_cancer" in c and not {"cancer_pulmao", "cancer_drg"} & set(c)
    at.text_input[0].set_value("5").run()                              # onco_sem_diagnostico: sem sentinela
    assert "primeiro_onco_data" in fields()                           # aí é a informação útil


def test_app_old_format_does_not_say_no_comorbidities(repo, monkeypatch):
    man = json.loads(repo.layout.manifest.read_text(encoding="utf-8"))
    man["config"]["versao_formato"] = 4
    repo.layout.manifest.write_text(json.dumps(man), encoding="utf-8")
    at = _open(repo, monkeypatch)
    assert any("--patients-only" in w.value for w in at.warning)
    assert any("indisponíveis neste processamento" in c.value for c in at.caption)
    assert not any("Sem comorbidades registradas" in c.value for c in at.caption)


def test_app_sankey_by_category(repo, monkeypatch):
    """Mostrar por categoria: filtros, sentinela e tabelas passam a ser as categorias (grupos de grupos)."""
    at = _open(repo, monkeypatch)
    next(r for r in at.radio if r.label == "Mostrar por").set_value("categoria").run()
    assert not at.exception, at.exception
    box = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert box.options == ["exames de imagem"]
    sent = next(s for s in at.selectbox if s.label == "Evento sentinela")
    assert set(sent.options) == {"todos", "exames laboratoriais", "procedimentos oncologicos", "CID de câncer"}
    hide = next(m for m in at.multiselect if m.label == "Esconder eventos do Sankey")
    assert "exames de imagem" in hide.options and "tomografia" not in hide.options
    box.set_value(["exames de imagem"]).run()
    assert any("**1 pacientes** no filtro" in m.value for m in at.markdown)
    tab = next(d.value for d in at.dataframe if list(d.value.columns) == ["categoria", "pacientes", "pct"])
    assert tab["categoria"].tolist() == ["exames de imagem"]


def test_app_patient_lines_by_category(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    next(r for r in at.radio if r.label == "Linhas por").set_value("categoria").run()
    assert not at.exception, at.exception
    lines = next(m for m in at.multiselect if m.label == "Linhas (categorias)")
    assert "exames de imagem" in lines.options and "tomografia" not in lines.options
