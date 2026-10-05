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

    assert "mes_relativo_sentinela" not in eventos().columns
    at.toggle[0].set_value(False).run()                       # desliga "Esconder colunas vazias"
    assert not at.exception, at.exception
    assert "mes_relativo_sentinela" in eventos().columns

    at.text_input[0].set_value("1").run()                    # paciente com sentinela: sempre aparece
    assert "mes_relativo_sentinela" in eventos().columns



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


def test_toda_coluna_tem_dica(repo):
    """Toda coluna que o app mostra tem descrição (cabeçalho com dica ao passar o mouse)."""
    from trajetorias.consulta.limpeza import ResumoLimpeza
    from trajetorias.consulta.sankey import AnaliseSankey
    from trajetorias.interface.dicionario import colunas, descricao
    ids = repo.coorte("cancer")
    lz = ResumoLimpeza(repo.qualidade(), repo.manifesto)
    tabelas = {
        "eventos": repo.trajetoria(1).relativa(),
        "pacientes": repo.pacientes(),
        **{v: repo.detalhe(v, 1) for v in ("pessoa", "endereco", "drg", "comorbidades", "programas")},
        "funil": lz.funil(), "grupos": lz.grupos(),
        "ranking": AnaliseSankey(repo.eventos_de(ids), repo.pacientes()).ranking(),
    }
    sem = {nome: [c for c in t.columns if not descricao(c)] for nome, t in tabelas.items()}
    assert not any(sem.values()), sem
    cfg = colunas(tabelas["eventos"])
    assert cfg["data"]["type_config"]["format"] == "DD/MM/YYYY"            # datas formatadas
    assert "negativo = antes" in cfg["mes_relativo_sentinela"]["help"]


def test_app_fichas_sem_id_pessoa(repo, monkeypatch):
    """O paciente já foi escolhido no topo: as fichas não repetem o id_pessoa."""
    at = _abrir(repo, monkeypatch)
    tabelas = [d.value for d in at.dataframe]
    pessoa = next(t for t in tabelas if "seq_individuo" in t.columns)
    assert len(pessoa) == 2 and "id_pessoa" not in pessoa.columns
    resumo = next(t for t in tabelas if "campo" in t.columns)
    assert "id_pessoa" not in resumo["campo"].tolist() and "grupo" in resumo["campo"].tolist()
    assert not any("id_pessoa" in t.columns for t in tabelas)


def test_app_introducao_e_nota_dos_grupos(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert [aba.label for aba in at.tabs][0] == "Introdução"              # primeira aba
    texto = " ".join(m.value for m in at.markdown)
    for grupo in ("cancer", "cancer_sem_data", "onco_sem_drg", "controle"):
        assert f"`{grupo}`" in texto
    assert "| `controle` | não | não | não | 1 (16.7%) |" in texto         # contagem ao vivo
    assert any(e.label == "O que significa cada grupo?" for e in at.expander)
    grupo = next(s for s in at.selectbox if s.label == "Grupo")
    assert "onco_sem_drg" in grupo.help


def test_introducao_mostra_as_regras_do_processamento(repo, monkeypatch):
    """A introdução lista as regras gravadas no manifesto (não um texto que pode desatualizar)."""
    from trajetorias.interface.introducao import termos
    at = _abrir(repo, monkeypatch)
    texto = " ".join(m.value for m in at.markdown)
    cfg = repo.manifesto["config"]
    for chave in ("padrao_oncologico", "excluir_oncologico", "especialidades_oncologicas", "excluir_drg"):
        for t in termos(cfg[chave]):
            assert f"`{t}`" in texto, (chave, t)
    for tipo in cfg["canceres_drg"]:
        assert f"| **{tipo}** |" in texto
    assert "`NEOPLASIA` e `RESPIRAT`" in texto and "pulmao|colorretal" in texto


def test_app_sankey_filtro_por_periodo(repo, monkeypatch):
    """Uma caixa por período (o mais próximo primeiro); limpar uma ou todas."""
    at = _abrir(repo, monkeypatch)
    rotulos = [m.label for m in at.multiselect]
    assert rotulos[1:5] == ["0 a 3 meses antes", "3 a 6 meses antes",
                           "6 a 12 meses antes", "12 a 24 meses antes"]
    caixa = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert caixa.options == ["tomografia"]
    caixa.set_value(["tomografia"]).run()
    assert not at.exception, at.exception
    assert any("**1 pacientes** no filtro" in m.value for m in at.markdown)

    sent = next(s for s in at.selectbox if s.label == "Evento sentinela")  # escolha única
    assert sent.options == ["todos", "biopsia", "quimioterapia"]
    sent.set_value("quimioterapia").run()                             # paciente 2: ninguém tem os 2
    assert any("**0 pacientes** no filtro" in m.value for m in at.markdown)

    next(b for b in at.button if b.label == "Limpar filtros").click().run()
    assert any("**2 pacientes** no filtro" in m.value for m in at.markdown)
    assert all(m.value == [] for m in at.multiselect[1:5])
    assert next(s for s in at.selectbox if s.label == "Evento sentinela").value == "todos"

    titulos = [m.value for m in at.markdown if m.value.startswith("**") and "meses antes**" in m.value]
    assert titulos == ["**0 a 3 meses antes**", "**3 a 6 meses antes**", "**6 a 12 meses antes**",
                       "**12 a 24 meses antes**"]                         # 1 tabela por período
    tab = next(d.value for d in at.dataframe if list(d.value.columns) == ["rotulo", "pacientes", "pct"])
    assert tab["rotulo"].tolist() == ["tomografia"]                       # 0 a 3 meses antes


def test_app_sankey_varios_filtros_em_periodos_diferentes(repo, monkeypatch):
    """Regressão: o navegador guarda a seleção pelo texto da opção. Se o texto mudar depois de
    filtrar (ex.: contagem no rótulo), a 2ª seleção derruba a 1ª. O texto tem de ser fixo."""
    at = _abrir(repo, monkeypatch)

    def caixas():
        return {m.label: m for m in at.multiselect[1:5]}

    antes = {k: list(m.options) for k, m in caixas().items()}
    caixas()["0 a 3 meses antes"].set_value(["tomografia"]).run()
    assert {k: list(m.options) for k, m in caixas().items()} == antes        # textos não mudaram
    caixas()["3 a 6 meses antes"].set_value(antes["3 a 6 meses antes"][:1]).run()
    assert not at.exception, at.exception
    assert {k: list(m.options) for k, m in caixas().items()} == antes
    assert caixas()["0 a 3 meses antes"].value == ["tomografia"]           # 1º filtro continua
    assert caixas()["3 a 6 meses antes"].value == antes["3 a 6 meses antes"][:1]
    assert any("pacientes** no filtro" in m.value and "0 a 3 meses antes: tomografia" in m.value
               and "3 a 6 meses antes" in m.value for m in at.markdown)


def test_app_esconder_eventos_do_sankey(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    caixa = next(m for m in at.multiselect if m.label == "Esconder eventos do Sankey")
    assert "Tira estes eventos" in caixa.help
    caixa.set_value(["tomografia"]).run()
    assert not at.exception, at.exception
    periodo = next(m for m in at.multiselect if m.label == "0 a 3 meses antes")
    assert "tomografia" not in periodo.options                         # sumiu dos filtros também



def test_app_explica_caixas_cinzas_do_sankey(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert any("**sem evento**" in c.value and "**demais eventos**" in c.value for c in at.caption)


def test_app_guia_do_sankey(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)
    assert any(e.label == "Como usar e como ler o Sankey" for e in at.expander)
    texto = " ".join(m.value for m in at.markdown)
    assert "#### Como é montado" in texto and "#### Exemplo de uso" in texto
    assert "veja **\"Como usar e como ler" in texto                       # introdução só aponta


def test_app_trajetoria_com_comorbidades(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)                     # paciente 1: 3 comorbidades com data
    assert any("Comorbidades: 3 registro(s) de 3 comorbidade(s)" in c.value for c in at.caption)
    at.text_input[0].set_value("3").run()              # paciente 3: sem comorbidades
    assert not at.exception, at.exception
    assert any("Sem comorbidades registradas" in c.value for c in at.caption)


def test_app_aba_comorbidades_antes_do_resumo(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)                       # paciente 1
    rotulos = [aba.label for aba in at.tabs]
    assert rotulos.index("Eventos") < rotulos.index("Comorbidades") < rotulos.index("Resumo")
    tabelas = [d.value for d in at.dataframe]
    assert any(list(t.columns[:3]) == ["data", "comorbidade", "classificacao"] for t in tabelas)
    assert any("programa" in t.columns and "cid" in t.columns for t in tabelas)


def test_app_resumo_sem_campos_repetidos(repo, monkeypatch):
    at = _abrir(repo, monkeypatch)                                      # paciente 1: tem sentinela

    def campos():
        return next(d.value for d in at.dataframe if "campo" in d.value.columns)["campo"].tolist()

    c = campos()
    assert "sentinela_data" in c and "primeiro_onco_data" not in c        # iguais: fica o sentinela
    assert "sentinela_evento" in c and "primeiro_onco_evento" not in c
    assert "tipo_cancer" in c and not {"cancer_pulmao", "cancer_drg"} & set(c)
    at.text_input[0].set_value("5").run()                              # onco_sem_drg: sem sentinela
    assert "primeiro_onco_data" in campos()                           # aí é a informação útil


def test_app_formato_antigo_nao_diz_sem_comorbidades(repo, monkeypatch):
    import json
    man = json.loads(repo.layout.manifesto.read_text(encoding="utf-8"))
    man["config"]["versao_formato"] = 4
    repo.layout.manifesto.write_text(json.dumps(man), encoding="utf-8")
    at = _abrir(repo, monkeypatch)
    assert any("--so-pacientes" in w.value for w in at.warning)
    assert any("indisponíveis neste processamento" in c.value for c in at.caption)
    assert not any("Sem comorbidades registradas" in c.value for c in at.caption)

