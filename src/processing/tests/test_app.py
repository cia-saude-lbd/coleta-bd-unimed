"""Clinical app (Streamlit), run headless with AppTest. The UI texts asserted are in Portuguese."""
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "clinical" / "interface" / "app.py")


def _open(repo, monkeypatch):
    monkeypatch.setenv("TRAJETORIAS_PASTA", str(repo.folder))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _metric(at, label):
    return next(m.value for m in at.metric if m.label == label)


def test_app_sankey(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any("3 pacientes" in m.value for m in at.markdown)        # 3 patients with a sentinel (1 by CID only)
    assert len(at.get("plotly_chart")) >= 1


def test_app_patient_dashboard(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    # default: group "cancer", the most active patient (id 1, 4 events)
    assert _metric(at, "Grupo") == "cancer"
    assert _metric(at, "Eventos") == "4"
    assert _metric(at, "Sentinela") == "10/01/2020"
    assert any("de 4 · página 1 de 1" in c.value for c in at.caption)   # paged table
    assert len(at.get("plotly_chart")) >= 2                              # Sankey + lines

    at.text_input[0].set_value("2").run()                                # search by id
    assert not at.exception, at.exception
    assert any("paciente 2" in c.value for c in at.caption)

    at.text_input[0].set_value("999").run()
    assert any("não está no processamento" in w.value for w in at.warning)


def test_app_without_cancer_shows_patient(repo, monkeypatch):
    """With no 'cancer' patient, the Sankey warns and the Paciente tab keeps working."""
    p = repo.folder / "pacientes.parquet"
    pat = pd.read_parquet(p)
    pat["grupo"] = "controle"
    pat.to_parquet(p, index=False)
    at = _open(repo, monkeypatch)
    assert any("Nenhum paciente com sentinela" in w.value for w in at.warning)
    assert _metric(at, "Grupo") == "controle"


def test_app_patient_dates_in_separate_cards(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert _metric(at, "Primeiro evento") == "05/06/2019"
    assert _metric(at, "Último evento") == "10/01/2020"


def test_app_full_record(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    labels = [tab.label for tab in at.tabs]
    assert {"Eventos", "Resumo", "Cadastro (pessoa)", "Endereços", "Internações (DRG)",
            "Comorbidades"} <= set(labels)
    assert any("2 linha(s)" in c.value for c in at.caption)           # pessoa: 2 cards


def test_app_hide_empty_columns(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    at.text_input[0].set_value("3").run()                    # controle: no sentinel

    def events():                                             # the record's events table
        return next(d.value for d in at.dataframe if {"data", "procedimento"} <= set(d.value.columns))

    assert "mes_relativo_sentinela" not in events().columns
    at.toggle[0].set_value(False).run()                       # turns off "Esconder colunas vazias"
    assert not at.exception, at.exception
    assert "mes_relativo_sentinela" in events().columns

    at.text_input[0].set_value("1").run()                    # patient with a sentinel: always shown
    assert "mes_relativo_sentinela" in events().columns


def test_app_renews_cache_when_reprocessed(repo, monkeypatch):
    """App open + processing redone: shows the new data without restarting."""
    at = _open(repo, monkeypatch)
    assert _metric(at, "Grupo") == "cancer"
    p = repo.folder / "pacientes.parquet"
    pat = pd.read_parquet(p)
    pat["grupo"] = "controle"
    pat.to_parquet(p, index=False)
    man = repo.folder / "manifesto.json"
    os.utime(man, (time.time() + 5, time.time() + 5))     # as if the manifest was rewritten
    at.run()
    assert not at.exception, at.exception
    assert _metric(at, "Grupo") == "controle"


def test_app_reloads_edited_code(repo, monkeypatch):
    """Package code edited with the app open: modules and cache are renewed."""
    at = _open(repo, monkeypatch)
    old = sys.modules["trajectories.core.query.repository"]
    f = Path(old.__file__)
    t = time.time() + 10
    os.utime(f, (t, t))                                       # as if the file was saved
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
    """Every column the app shows has a description (header with a tooltip)."""
    from trajectories.clinical.interface.dictionary import columns, description
    from trajectories.clinical.query.cleaning import EventCleaning
    from trajectories.clinical.query.sankey import SankeyAnalysis
    ids = repo.cohort("cancer")
    cs = EventCleaning(repo.quality(), repo.manifest)
    tables = {
        "eventos": repo.trajectory(1).relative_items(),
        "pacientes": repo.patients(),
        **{v: repo.detail(v, 1) for v in ("pessoa", "endereco", "drg", "comorbidades", "programas")},
        "funil": cs.funnel(), "grupos": cs.groups(),
        "ranking": SankeyAnalysis(repo.items_of(ids), repo.patients()).ranking(),
    }
    missing = {name: [c for c in t.columns if not description(c)] for name, t in tables.items()}
    assert not any(missing.values()), missing
    cfg = columns(tables["eventos"])
    assert cfg["data"]["type_config"]["format"] == "DD/MM/YYYY"            # formatted dates
    assert "negativo = antes" in cfg["mes_relativo_sentinela"]["help"]


def test_app_records_without_id_pessoa(repo, monkeypatch):
    """The patient was already chosen at the top: the records do not repeat id_pessoa."""
    at = _open(repo, monkeypatch)
    tables = [d.value for d in at.dataframe]
    person = next(t for t in tables if "seq_individuo" in t.columns)
    assert len(person) == 2 and "id_pessoa" not in person.columns
    summary = next(t for t in tables if "campo" in t.columns)
    assert "id_pessoa" not in summary["campo"].tolist() and "grupo" in summary["campo"].tolist()
    assert not any("id_pessoa" in t.columns for t in tables)


def test_app_intro_and_groups_note(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert [tab.label for tab in at.tabs][0] == "Introdução"              # first tab
    text = " ".join(m.value for m in at.markdown)
    for group in ("cancer", "cancer_sem_data", "onco_sem_drg", "controle"):
        assert f"`{group}`" in text
    assert "| `controle` | não | não | não | 1 (14.3%) |" in text          # live count
    assert any(e.label == "O que significa cada grupo?" for e in at.expander)
    group = next(s for s in at.selectbox if s.label == "Grupo")
    assert "onco_sem_drg" in group.help


def test_intro_shows_the_processing_rules(repo, monkeypatch):
    """The intro lists the rules saved in the manifest (not a text that can get outdated)."""
    from trajectories.clinical.interface.intro import terms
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
        assert f"| **{kind}** | C" in text                                # CID table


def test_app_sankey_filter_per_period(repo, monkeypatch):
    """One box per period (the nearest first); clear one or all."""
    at = _open(repo, monkeypatch)
    labels = [m.label for m in at.multiselect]
    assert labels[1:5] == ["0 a 3 meses antes", "3 a 6 meses antes",
                           "6 a 12 meses antes", "12 a 24 meses antes"]
    box = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert box.options == ["tomografia"]
    box.set_value(["tomografia"]).run()
    assert not at.exception, at.exception
    assert any("**1 pacientes** no filtro" in m.value for m in at.markdown)

    sent = next(s for s in at.selectbox if s.label == "Evento sentinela")  # single choice
    assert sent.options == ["todos", "biopsia", "quimioterapia", "CID de câncer"]
    sent.set_value("quimioterapia").run()                             # patient 2: nobody has both
    assert any("**0 pacientes** no filtro" in m.value for m in at.markdown)

    next(b for b in at.button if b.label == "Limpar filtros").click().run()
    assert any("**3 pacientes** no filtro" in m.value for m in at.markdown)
    assert all(m.value == [] for m in at.multiselect[1:5])
    assert next(s for s in at.selectbox if s.label == "Evento sentinela").value == "todos"

    titles = [m.value for m in at.markdown if m.value.startswith("**") and "meses antes**" in m.value]
    assert titles == ["**0 a 3 meses antes**", "**3 a 6 meses antes**", "**6 a 12 meses antes**",
                      "**12 a 24 meses antes**"]                          # 1 table per period
    tab = next(d.value for d in at.dataframe if list(d.value.columns) == ["rotulo", "pacientes", "pct"])
    assert tab["rotulo"].tolist() == ["tomografia"]                       # 0 to 3 months before


def test_app_sankey_several_filters_in_different_periods(repo, monkeypatch):
    """Regression: the browser keeps the selection by the option text. If the text changes after
    filtering (e.g. a count in the label), the 2nd selection drops the 1st. The text must be fixed."""
    at = _open(repo, monkeypatch)

    def boxes():
        return {m.label: m for m in at.multiselect[1:5]}

    before = {k: list(m.options) for k, m in boxes().items()}
    boxes()["0 a 3 meses antes"].set_value(["tomografia"]).run()
    assert {k: list(m.options) for k, m in boxes().items()} == before        # texts did not change
    boxes()["3 a 6 meses antes"].set_value(before["3 a 6 meses antes"][:1]).run()
    assert not at.exception, at.exception
    assert {k: list(m.options) for k, m in boxes().items()} == before
    assert boxes()["0 a 3 meses antes"].value == ["tomografia"]            # 1st filter stays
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
    assert "tomografia" not in period.options                          # gone from the filters too


def test_app_explains_grey_boxes_of_sankey(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any("**sem evento**" in c.value and "**demais eventos**" in c.value for c in at.caption)


def test_app_sankey_guide(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    assert any(e.label == "Como usar e como ler o Sankey" for e in at.expander)
    text = " ".join(m.value for m in at.markdown)
    assert "#### Como é montado" in text and "#### Exemplo de uso" in text
    assert "veja **\"Como usar e como ler" in text                        # the intro only points to it


def test_app_trajectory_per_year(repo, monkeypatch):
    at = _open(repo, monkeypatch)
    gran = next(s for s in at.selectbox if s.label == "Agrupar por")
    assert gran.options == ["dia", "semana", "mês", "ano"]               # labels shown to the user
    gran.set_value("year").run()
    assert not at.exception, at.exception
    assert any("Comorbidades: 3 registro(s)" in c.value for c in at.caption)


def test_app_trajectory_with_comorbidities(repo, monkeypatch):
    at = _open(repo, monkeypatch)                      # patient 1: 3 dated comorbidities
    assert any("Comorbidades: 3 registro(s) de 3 comorbidade(s)" in c.value for c in at.caption)
    at.text_input[0].set_value("3").run()              # patient 3: no comorbidities
    assert not at.exception, at.exception
    assert any("Sem comorbidades registradas" in c.value for c in at.caption)


def test_app_comorbidities_tab_before_summary(repo, monkeypatch):
    at = _open(repo, monkeypatch)                        # patient 1
    labels = [tab.label for tab in at.tabs]
    assert labels.index("Eventos") < labels.index("Comorbidades") < labels.index("Resumo")
    tables = [d.value for d in at.dataframe]
    assert any(list(t.columns[:3]) == ["data", "comorbidade", "classificacao"] for t in tables)
    assert any("programa" in t.columns and "cid" in t.columns for t in tables)


def test_app_summary_without_repeated_fields(repo, monkeypatch):
    at = _open(repo, monkeypatch)                                       # patient 1: has a sentinel

    def fields():
        return next(d.value for d in at.dataframe if "campo" in d.value.columns)["campo"].tolist()

    c = fields()
    assert "sentinela_data" in c and "primeiro_onco_data" not in c        # equal: the sentinel stays
    assert "sentinela_evento" in c and "primeiro_onco_evento" not in c
    assert "tipo_cancer" in c and not {"cancer_pulmao", "cancer_drg"} & set(c)
    at.text_input[0].set_value("5").run()                              # onco_sem_drg: no sentinel
    assert "primeiro_onco_data" in fields()                           # then it is the useful information


def test_app_old_format_does_not_say_no_comorbidities(repo, monkeypatch):
    man = json.loads(repo.layout.manifest.read_text(encoding="utf-8"))
    man["config"]["versao_formato"] = 4
    repo.layout.manifest.write_text(json.dumps(man), encoding="utf-8")
    at = _open(repo, monkeypatch)
    assert any("--patients-only" in w.value for w in at.warning)
    assert any("indisponíveis neste processamento" in c.value for c in at.caption)
    assert not any("Sem comorbidades registradas" in c.value for c in at.caption)
