from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "trajetorias" / "interface" / "app.py")


def _abrir(repo, monkeypatch):
    monkeypatch.setenv("TRAJETORIAS_PASTA", str(repo.pasta))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _metrica(at, rotulo):
    return next(m.value for m in at.metric if m.label == rotulo)


def test_app_sankey(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert any("2 pacientes" in m.value for m in at.markdown)        # 2 pacientes com sentinela
    assert len(at.get("plotly_chart")) >= 1


def test_app_paciente_dashboard(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    # padrão: grupo "cancer", o paciente mais ativo (id 1, 4 eventos)
    assert _metrica(at, "Grupo") == "cancer"
    assert _metrica(at, "Eventos") == "4"
    assert _metrica(at, "Sentinela") == "10/01/2020"
    assert any("de 4 · página 1 de 1" in c.value for c in at.caption)   # tabela paginada
    assert len(at.get("plotly_chart")) >= 2                              # Sankey + linhas

    at.text_input[0].set_value("2").run()                                # busca por id
    assert not at.exception, at.exception
    assert any("paciente 2" in c.value for c in at.caption)

    at.text_input[0].set_value("999").run()
    assert any("não está no processamento" in w.value for w in at.warning)


def test_app_sem_cancer_mostra_paciente(repo, monkeypatch):
    """Sem nenhum paciente 'cancer', o Sankey avisa e a aba Paciente segue funcionando."""
    p = repo.pasta / "pacientes.parquet"
    pac = pd.read_parquet(p)
    pac["grupo"] = "controle"
    pac.to_parquet(p, index=False)
    at = _abrir(repo, monkeypatch)
    assert any("Nenhum paciente com sentinela" in w.value for w in at.warning)
    assert _metrica(at, "Grupo") == "controle"


def test_app_paciente_datas_em_cartoes_separados(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert _metrica(at, "Primeiro evento") == "05/06/2019"
    assert _metrica(at, "Último evento") == "10/01/2020"


def test_app_ficha_completa(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    rotulos = [aba.label for aba in at.tabs]
    assert {"Eventos", "Resumo", "Cadastro (pessoa)", "Endereços", "Internações (DRG)",
            "Comorbidades"} <= set(rotulos)
    assert any("2 linha(s)" in c.value for c in at.caption)           # pessoa: 2 carteirinhas


def test_app_esconder_colunas_vazias(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    at.text_input[0].set_value("3").run()                    # controle: sem sentinela
    def eventos():                                            # a tabela de eventos da ficha
        return next(d.value for d in at.dataframe if {"data", "procedimento"} <= set(d.value.columns))

    assert "meses_ate_sentinela" not in eventos().columns
    at.toggle[0].set_value(False).run()                       # desliga "Esconder colunas vazias"
    assert not at.exception, at.exception
    assert "meses_ate_sentinela" in eventos().columns

    at.text_input[0].set_value("1").run()                    # paciente com sentinela: sempre aparece
    assert "meses_ate_sentinela" in eventos().columns



def test_app_renova_cache_quando_reprocessa(repo, monkeypatch):
    """App aberto + processamento refeito: mostra os dados novos sem reiniciar."""
    import os
    import time
    at = _abrir(repo, monkeypatch)
    assert _metrica(at, "Grupo") == "cancer"
    p = repo.pasta / "pacientes.parquet"
    pac = pd.read_parquet(p)
    pac["grupo"] = "controle"
    pac.to_parquet(p, index=False)
    man = repo.pasta / "manifesto.json"
    os.utime(man, (time.time() + 5, time.time() + 5))     # como se o manifesto fosse regravado
    at.run()
    assert not at.exception, at.exception
    assert _metrica(at, "Grupo") == "controle"


def test_app_recarrega_codigo_editado(repo, monkeypatch):
    """Código do pacote editado com o app aberto: módulos e cache são renovados."""
    import os
    import sys
    import time
    at = _abrir(repo, monkeypatch)
    antigo = sys.modules["trajetorias.consulta.repositorio"]
    arq = Path(antigo.__file__)
    t = time.time() + 10
    os.utime(arq, (t, t))                                     # como se o arquivo fosse salvo
    at.run()
    assert not at.exception, at.exception
    assert sys.modules["trajetorias.consulta.repositorio"] is not antigo


def test_app_limpeza_dos_dados(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert "Limpeza dos dados" in [aba.label for aba in at.tabs]
    assert _metrica(at, "Eventos finais") == f"{repo.manifesto['n_eventos']:,}"
    assert any("Item não clínico" in d.value.get("etapa", pd.Series(dtype=str)).tolist()
               for d in at.dataframe if "etapa" in d.value.columns)
