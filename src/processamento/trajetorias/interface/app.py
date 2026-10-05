"""Explorador de trajetórias (Streamlit). Abra com `python main.py app`.
Aba Introdução: como ler o app, como identificamos câncer, os 4 grupos, cuidados.
Aba Sankey: uma caixa de filtro por período antes do sentinela (o mais próximo primeiro).
Aba Paciente: escolha um paciente; gráfico de eventos e tabela paginada.
Aba Limpeza dos dados: o que foi descartado, colapsado ou removido no processamento.

Desempenho: cada aba é um fragmento (um clique reexecuta só a própria aba) e tudo que lê
disco ou varre a base fica em cache, renovado quando o processamento ou o código muda."""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

PACOTE = Path(__file__).resolve().parents[1]                    # src/processamento/trajetorias
sys.path.insert(0, str(PACOTE.parent))


def versao_codigo():
    return max(p.stat().st_mtime for p in PACOTE.rglob("*.py"))


# O Streamlit só recarrega este arquivo: se outro .py do pacote mudou com o app aberto,
# descarta os módulos antigos para importar os novos.
VERSAO_CODIGO = versao_codigo()
if getattr(sys.modules.get("trajetorias"), "_versao", VERSAO_CODIGO) != VERSAO_CODIGO:
    for _m in [m for m in sys.modules if m == "trajetorias" or m.startswith("trajetorias.")]:
        del sys.modules[_m]
import trajetorias  # noqa: E402
trajetorias._versao = VERSAO_CODIGO
from trajetorias.config.armazenamento import VERSAO_FORMATO  # noqa: E402
from trajetorias.config.config import Config  # noqa: E402
from trajetorias.consulta.limpeza import ResumoLimpeza  # noqa: E402
from trajetorias.interface.dicionario import colunas, descricao  # noqa: E402
from trajetorias.interface.introducao import AJUDA_GRUPO, guia_sankey, introducao, nota_grupos  # noqa: E402
from trajetorias.consulta.repositorio import RepositorioTrajetorias  # noqa: E402
from trajetorias.consulta.sankey import JANELAS_PADRAO, SENTINELA, AnaliseSankey  # noqa: E402

st.set_page_config(page_title="Trajetórias", layout="wide")
LIMITE_LISTA = 1000          # a lista de seleção mostra só os N pacientes mais ativos


def _args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", default=os.getenv("TRAJETORIAS_PASTA"))
    return ap.parse_known_args(sys.argv[1:])[0]


def versao_cache(pasta):
    """Muda quando o processamento é refeito ou qualquer .py do pacote muda: o cache não
    devolve objetos criados com a classe antiga."""
    manifesto = (Path(pasta) if pasta else Config().saida) / "manifesto.json"
    return (manifesto.stat().st_mtime if manifesto.exists() else 0, VERSAO_CODIGO)


@st.cache_resource
def carregar_repo(pasta, versao):
    return RepositorioTrajetorias(pasta)


@st.cache_resource(show_spinner="Preparando a base do Sankey (só na 1ª vez após cada processamento)...")
def carregar_presenca(pasta, versao):
    return carregar_repo(pasta, versao).presenca_sankey()


@st.cache_data
def rotulos_sankey(pasta, versao):
    return sorted(carregar_presenca(pasta, versao)["rotulo"].dropna().unique())


@st.cache_resource(max_entries=8)
def carregar_analise(pasta, tipo, ignorar, versao):
    repo = carregar_repo(pasta, versao)
    pac = repo.pacientes()
    coorte = pac[pac["id_pessoa"].isin(repo.coorte("cancer", tipo or None))]
    return AnaliseSankey.da_presenca(carregar_presenca(pasta, versao), coorte, JANELAS_PADRAO, ignorar)


@st.cache_data
def grupos_disponiveis(pasta, versao):
    return sorted(carregar_repo(pasta, versao).pacientes()["grupo"].dropna().unique())


@st.cache_data(max_entries=32)
def lista_pacientes(pasta, versao, grupo, tipo):
    """{id_pessoa: n_eventos} dos LIMITE_LISTA pacientes mais ativos do filtro."""
    pac = carregar_repo(pasta, versao).pacientes()
    m = pd.Series(True, index=pac.index) if grupo == "todos" else pac["grupo"].eq(grupo)
    if tipo != "todos":
        m &= pac[f"cancer_{tipo}"].fillna(False).astype(bool)
    top = pac.loc[m, ["id_pessoa", "n_eventos"]].nlargest(LIMITE_LISTA, "n_eventos", keep="first")
    return dict(zip(top["id_pessoa"].astype(int), top["n_eventos"].astype(int)))


@st.cache_resource(max_entries=32)
def carregar_trajetoria(pasta, versao, pid):
    return carregar_repo(pasta, versao).trajetoria(pid)


@st.cache_data(max_entries=128)
def carregar_detalhe(pasta, versao, view, pid):
    return carregar_repo(pasta, versao).detalhe(view, pid)


try:
    PASTA = _args().pasta
    VERSAO = versao_cache(PASTA)
    repo = carregar_repo(PASTA, VERSAO)
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()

man = repo.manifesto
st.sidebar.caption(f"Processado em {man['gerado_em']} · regras {man['config']['assinatura']}")
st.sidebar.write({k: v for k, v in man["grupos"].items()})
FORMATO_ANTIGO = man["config"].get("versao_formato") != VERSAO_FORMATO
AVISO_FORMATO = ("Este processamento foi feito numa versão anterior do formato: as tabelas de comorbidades "
                 "e programas não estão disponíveis. Atualize com `python main.py processar --so-pacientes` "
                 "(refaz só pacientes e detalhes, sem reprocessar os eventos).")
if FORMATO_ANTIGO:
    st.warning(AVISO_FORMATO)

aba_intro, aba_sankey, aba_paciente, aba_limpeza = st.tabs(
    ["Introdução", "Sankey", "Paciente", "Limpeza dos dados"])

with aba_intro:
    introducao(man)

PERIODOS = {nome: f"{-fim} a {-ini} meses antes" for nome, ini, fim in JANELAS_PADRAO}


TODOS = "todos"


def limpar(chave_sentinela, chaves_periodos):
    st.session_state[chave_sentinela] = TODOS
    for k in chaves_periodos:
        st.session_state[k] = []


@st.fragment
def sankey():
    guia_sankey()
    c1, c2, c3 = st.columns([1, 1, 2])
    tipo = c1.selectbox("Câncer", ["", "pulmao", "prostata", "colorretal"],
                        format_func=lambda x: x or "todos")
    top_k = c2.slider("Eventos por janela", 3, 15, 8)
    rotulos_todos = rotulos_sankey(PASTA, VERSAO) if man["grupos"].get("cancer") else []
    ignorar = tuple(c3.multiselect(
        "Esconder eventos do Sankey", rotulos_todos, default=[],
        placeholder="nenhum (ex.: outros: servico complementar, hemograma)",
        help="Tira estes eventos do gráfico, das tabelas e dos filtros de período, como se o paciente "
             "não os tivesse feito. Útil para eventos muito comuns (exames de rotina, \"outros: ...\") "
             "que aparecem como mais frequentes em todo período e escondem o resto. "
             "Ao esconder ou mostrar eventos, os filtros de período são zerados."))

    analise = carregar_analise(PASTA, tipo, ignorar, VERSAO)
    if not analise.base:
        st.warning("Nenhum paciente com sentinela nesta coorte "
                   "(precisa de DRG de câncer + evento oncológico). Veja a aba Paciente.")
        return

    # Uma caixa por janela (a mais próxima do sentinela primeiro) + uma para o evento sentinela.
    prefixo = f"filtro::{tipo}::{ignorar}"
    chave_sent = f"{prefixo}::{SENTINELA}"
    caixas = {j: f"{prefixo}::{j}" for j in analise.janelas_proximas}
    sent_escolhido = st.session_state.get(chave_sent, TODOS)
    filtros = ([(SENTINELA, sent_escolhido)] if sent_escolhido != TODOS else []) + \
        [(j, r) for j, k in caixas.items() for r in st.session_state.get(k, [])]
    n = len(analise.pacientes(filtros))
    base = analise.ranking([], top=None)

    st.markdown("**Mostrar só pacientes que tiveram...** — cada caixa é um período antes do sentinela. "
                "Com mais de um evento escolhido, o paciente precisa ter tido **todos**. "
                "Os eventos estão do mais para o menos frequente; quantos pacientes do filtro atual "
                "tiveram cada um está na tabela abaixo do gráfico.")
    # O navegador guarda a seleção pelo TEXTO da opção: ele não pode mudar entre um filtro e
    # outro (ex.: contagens no texto), senão a seleção anterior se perde. Opções fixas = base.
    cols = st.columns(len(caixas) + 1)
    # cada paciente tem um único evento sentinela: escolha única
    cols[0].selectbox("Evento sentinela", [TODOS] + analise.sentinelas().index.tolist(), key=chave_sent)
    for col, (janela, chave) in zip(cols[1:], caixas.items()):
        opcoes = base.loc[base["janela"].astype(str) == janela, "rotulo"].tolist()
        col.multiselect(PERIODOS[janela], opcoes, key=chave, placeholder=TODOS)

    cab = st.columns([4, 1])
    cab[0].markdown(f"**{n:,} pacientes** no filtro — "
                    + (" · ".join(f"`{PERIODOS.get(j, 'sentinela')}: {r}`" for j, r in filtros)
                       or "base completa"))
    cab[1].button("Limpar filtros", disabled=not filtros, on_click=limpar, args=(chave_sent, list(caixas.values())))

    st.caption(
        "Cada coluna é um período antes do sentinela; o paciente aparece pelo evento que ele mais teve "
        "naquele período. **sem evento**: nenhum atendimento no período (ou só eventos escondidos). "
        f"**demais eventos**: teve atendimento, mas o evento principal não está entre os {top_k} mais "
        "comuns do período (aumente \"Eventos por janela\" para ver mais). Não confundir com os eventos "
        "\"outros: ...\" (ex.: outros: servico complementar), que são itens que nenhuma regra classificou.")
    st.plotly_chart(analise.figura(filtros, top_k), width="stretch")

    st.subheader("Eventos mais frequentes por período")
    st.caption("Uma tabela por período, do mais próximo do sentinela ao mais distante, "
               "com os pacientes do filtro atual.")
    rk = analise.ranking(filtros, top=top_k)
    for col, janela in zip(st.columns(len(analise.janelas_proximas)), analise.janelas_proximas):
        tab = rk.loc[rk["janela"].astype(str) == janela, ["rotulo", "pacientes", "pct"]]
        col.markdown(f"**{PERIODOS[janela]}**")
        if tab.empty:
            col.caption("Nenhum evento neste período.")
            continue
        col.dataframe(tab, hide_index=True, width="stretch", column_config=colunas(
            tab, formatos={"pacientes": "localized", "pct": "%.1f%%"},
            pacientes=f"Nº de pacientes do filtro que tiveram o evento de {PERIODOS[janela]}",
            pct="% dos pacientes do filtro atual"))


with aba_sankey:
    sankey()


def _data(v):
    return "-" if v is None or pd.isna(v) else f"{pd.Timestamp(v):%d/%m/%Y}"


def _valor_cartao(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "-"
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return _data(v)
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    return str(v)


def escolher_paciente():
    """Filtros + lista dos pacientes mais ativos; a busca por id tem prioridade."""
    nota_grupos(man.get("grupos", {}))
    f1, f2, f3 = st.columns([1, 1, 2])
    grupos = ["todos"] + grupos_disponiveis(PASTA, VERSAO)
    grupo = f1.selectbox("Grupo", grupos, index=grupos.index("cancer") if "cancer" in grupos else 0,
                         help=AJUDA_GRUPO)
    tipo = f2.selectbox("Câncer", ["todos", "pulmao", "prostata", "colorretal"], key="tipo_paciente")
    busca = f3.text_input("Buscar por id_pessoa", placeholder="ex.: 196573").strip()
    if busca:
        if not busca.isdigit():
            st.error("Digite só números.")
            return None
        return int(busca)
    n_ev = lista_pacientes(PASTA, VERSAO, grupo, tipo)
    if not n_ev:
        st.info("Nenhum paciente com esses filtros.")
        return None
    return st.selectbox(f"Paciente ({len(n_ev):,} mais ativos do filtro)", list(n_ev),
                        format_func=lambda i: f"{i}  ·  {n_ev[i]:,} eventos")


def grafico(t):
    rot_paciente = t.eventos["rotulo"].value_counts().index.tolist()
    c1, c2, c3 = st.columns([2, 1, 2])
    rotulos = c1.multiselect("Linhas (rótulos)", rot_paciente, default=rot_paciente[:5],
                             key=f"rot::{t.id_pessoa}")
    auto = t.granularidade_auto()
    opcoes = list(t.GRANULARIDADES)
    gran = c2.selectbox("Agrupar por", opcoes, index=opcoes.index(auto), key=f"gran::{t.id_pessoa}")
    periodos = list(t.serie(gran, rotulos=[]).index)
    inicio, fim = periodos[0], periodos[-1]
    if len(periodos) > 1:
        fmt = "%m/%Y" if gran == "mês" else "%d/%m/%Y"
        inicio, fim = c3.select_slider("Período", options=periodos, value=(inicio, fim),
                                       format_func=lambda p: f"{p:{fmt}}", key=f"per::{t.id_pessoa}::{gran}")

    # Comorbidades (uma tabela do paciente, como pessoa ou drg) logo abaixo, no mesmo eixo de tempo.
    com = carregar_detalhe(PASTA, VERSAO, "comorbidades", t.id_pessoa)
    com = com.dropna(subset=["data"]) if "data" in com else com.iloc[0:0]
    if FORMATO_ANTIGO or com.empty:
        st.plotly_chart(t.figura_linhas(gran, rotulos, inicio=inicio, fim=fim), width="stretch")
        # formato antigo: não dá para saber se há comorbidades; não dizer "sem comorbidades"
        st.caption("Comorbidades indisponíveis neste processamento (formato antigo)." if FORMATO_ANTIGO
                   else "Sem comorbidades registradas para este paciente.")
        return
    completo = inicio == periodos[0] and fim == periodos[-1]     # período inteiro: mostra todas as comorbidades
    st.plotly_chart(t.figura_com_comorbidades(com, gran, rotulos, inicio=inicio, fim=fim, expandir=completo),
                    width="stretch")
    fora = 0 if completo else int(((com["data"] < inicio) | (com["data"] > fim + pd.Timedelta(days=31))).sum())
    st.caption(f"Comorbidades: {len(com):,} registro(s) de {com['comorbidade'].nunique():,} comorbidade(s)"
               + (f" · {fora} fora do período escolhido" if fora else "")
               + ". Losango azul-turquesa = registrada antes do sentinela; magenta vazado = depois. "
                 "A faixa vermelha clara marca os 24 meses antes do sentinela.")


COLUNAS_PRINCIPAIS = ["data", "rotulo", "procedimento", "especialidade", "oncologico",
                      "mes_relativo_sentinela"]
TITULOS_DETALHE = {"pessoa": "Cadastro (pessoa)", "endereco": "Endereços", "drg": "Internações (DRG)"}
ABAS_PACIENTE = ["Eventos", "Comorbidades", "Resumo"] + list(TITULOS_DETALHE.values())


def aba_comorbidades(t, esconder):
    """Duas tabelas do paciente: comorbidades (com o mês em relação ao sentinela) e programas de cuidado."""
    if FORMATO_ANTIGO:
        st.warning(AVISO_FORMATO)
        return
    comorb = carregar_detalhe(PASTA, VERSAO, "comorbidades", t.id_pessoa).drop(columns="id_pessoa", errors="ignore")
    programas = carregar_detalhe(PASTA, VERSAO, "programas", t.id_pessoa).drop(columns="id_pessoa", errors="ignore")
    if "comorbidade" not in comorb:                       # sem registro (ou processamento antigo)
        comorb = pd.DataFrame(columns=["data", "comorbidade", "classificacao"])
    comorb = t.relativo(comorb)
    st.markdown(f"**Comorbidades** — {len(comorb):,} registro(s) de {comorb['comorbidade'].nunique():,} "
                "comorbidade(s), em ordem de data")
    if comorb.empty:
        st.caption("Nenhuma comorbidade registrada.")
    else:
        tab = _sem_vazias(comorb, esconder)
        st.dataframe(tab, hide_index=True, width="stretch", column_config=colunas(
            tab, data="Data do evento clínico que registrou a comorbidade (dat_evento)"))
    st.markdown(f"**Programas de cuidado** — {len(programas):,} programa(s) em que o paciente está "
                "(linhas de cuidado e produtos; não são comorbidades)")
    if programas.empty:
        st.caption("Nenhum programa de cuidado.")
    else:
        tab = _sem_vazias(programas, esconder)
        st.dataframe(tab, hide_index=True, width="stretch", column_config=colunas(
            tab, data="Data do programa (atendimento, entrada ou marcação), quando informada"))


# Campos que repetem outro: o sentinela É o 1º evento oncológico de quem tem DRG de câncer, e
# tipo_cancer já resume os cancer_<tipo>.
REPETEM = {"primeiro_onco_data": "sentinela_data", "primeiro_onco_evento": "sentinela_evento"}
RESUMIDOS_EM_TIPO = ("cancer_pulmao", "cancer_prostata", "cancer_colorretal", "cancer_drg")


def campos_do_resumo(meta):
    """Linha do paciente sem id_pessoa e sem campos que repetem o valor de outro."""
    m = meta.drop(["id_pessoa", *RESUMIDOS_EM_TIPO], errors="ignore")
    repetidos = [c for c, igual in REPETEM.items()
                 if c in m and igual in m and pd.notna(m[c]) and str(m[c]) == str(m[igual])]
    return m.drop(repetidos)


def _sem_vazias(df, esconder):
    return df.dropna(axis=1, how="all") if esconder else df


def tabela_paginada(t, esconder):
    # colunas vazias são avaliadas no paciente inteiro, para não mudarem entre páginas
    ev = _sem_vazias(t.relativa()[COLUNAS_PRINCIPAIS], esconder)
    c1, c2, c3 = st.columns([1, 1, 3])
    tamanho = c1.selectbox("Linhas por página", [10, 25, 50, 100], key=f"tam::{t.id_pessoa}")
    n_pag = max(1, -(-len(ev) // tamanho))
    pag = c2.number_input("Página", min_value=1, max_value=n_pag, value=1, step=1,
                          key=f"pag::{t.id_pessoa}::{tamanho}")
    ini = (pag - 1) * tamanho
    c3.caption(f"Eventos {ini + 1:,}–{min(ini + tamanho, len(ev)):,} de {len(ev):,} · página {pag} de {n_pag}")
    pagina = ev.iloc[ini:ini + tamanho]
    st.dataframe(pagina, hide_index=True, width="stretch", column_config=colunas(pagina))


@st.fragment
def paciente():
    pid = escolher_paciente()
    if pid is not None:
        t = carregar_trajetoria(PASTA, VERSAO, pid)
        if t.meta.empty and t.eventos.empty:
            st.warning(f"Paciente {pid} não está no processamento.")
        else:
            st.caption(t.resumo())
            m = t.meta
            cartoes = t.cartoes()                       # os mesmos de repo.trajetoria(id).cartoes()
            for col, (rotulo, valor) in zip(st.columns(len(cartoes)), cartoes.items()):
                col.metric(rotulo, _valor_cartao(valor))

            if t.eventos.empty:
                st.info("Paciente sem eventos no período processado.")
            else:
                st.subheader("Trajetória")
                grafico(t)

            st.subheader("Ficha do paciente")
            esconder = st.toggle("Esconder colunas vazias", value=True, key=f"vazias::{pid}")
            abas = st.tabs(ABAS_PACIENTE)
            with abas[0]:
                if t.eventos.empty:
                    st.info("Sem eventos.")
                else:
                    tabela_paginada(t, esconder)
            with abas[1]:
                aba_comorbidades(t, esconder)
            with abas[2]:
                campos = campos_do_resumo(m)
                resumo = pd.DataFrame({"campo": campos.index,
                                       "valor": [None if pd.isna(v) else str(v) for v in campos],
                                       "descrição": [descricao(c) for c in campos.index]})
                resumo = resumo.dropna(subset=["valor"]) if esconder else resumo
                st.dataframe(resumo, hide_index=True, width="stretch", column_config=colunas(resumo))
            for aba, view in zip(abas[3:], TITULOS_DETALHE):
                with aba:
                    # o paciente já está escolhido acima: id_pessoa não precisa aparecer
                    det = carregar_detalhe(PASTA, VERSAO, view, pid).drop(columns="id_pessoa", errors="ignore")
                    if det.empty:
                        st.info(f"Sem registros em `{view}` para este paciente.")
                    else:
                        st.caption(f"{len(det):,} linha(s) · {det.shape[1]} colunas")
                        det = _sem_vazias(det, esconder)
                        st.dataframe(det, hide_index=True, width="stretch", column_config=colunas(det))

with aba_paciente:
    paciente()

with aba_limpeza:
    lz = ResumoLimpeza(repo.qualidade(), man)
    funil = lz.funil()
    lidas = int(funil["restantes"].iloc[0])
    comp = man.get("competencias", [])
    k = st.columns(4)
    k[0].metric("Linhas lidas (requisitante)", f"{lidas:,}")
    k[1].metric("Eventos finais", f"{lz.eventos_finais:,}",
                help="linhas que viraram evento depois de todos os cortes abaixo")
    k[2].metric("Aproveitamento", f"{100 * lz.eventos_finais / max(1, lidas):.1f}%")
    k[3].metric("Pacientes", f"{man.get('n_pacientes', 0):,}")
    st.caption(f"Processado em {man['gerado_em']} · {len(comp)} competências "
               f"({comp[0] if comp else '-'} a {comp[-1] if comp else '-'}) · período "
               f"{man['config']['data_inicio']} a {man['config']['data_fim']} · regras {man['config']['assinatura']}")

    st.subheader("Do requisitante aos eventos")
    st.plotly_chart(lz.figura_funil(), width="stretch")
    st.dataframe(funil, hide_index=True, width="stretch", column_config=colunas(
        funil, formatos={"removidas": "localized", "restantes": "localized", "% removidas": "%.1f%%"}))

    st.subheader("Dimensões do paciente")
    st.caption("pessoa, endereço, DRG e comorbidades: o que foi descartado ou colapsado ao montar "
               "1 linha por paciente")
    dim = lz.dimensoes()
    st.dataframe(dim, width="stretch", column_config=colunas(dim, pessoa="Contadores da view pessoa", endereco="Contadores da view endereco", drg="Contadores da view drg", comorbidades="Contadores da view comorbidades"))

    st.subheader("Grupos de pacientes")
    grupos = lz.grupos()
    st.dataframe(grupos, hide_index=True, width="stretch", column_config=colunas(
        grupos, formatos={"pacientes": "localized", "%": "%.1f%%"},
        pacientes="Nº de pacientes no grupo", **{"%": "% do total de pacientes"}))

    if lz.colunas_removidas:
        st.subheader("Colunas removidas (sem informação)")
        rem = pd.DataFrame([(o, c, m) for o, cols in lz.colunas_removidas.items()
                            for c, m in cols.items()], columns=["view", "coluna", "motivo"])
        st.dataframe(rem, hide_index=True, width="stretch",
                     column_config=colunas(rem, motivo="Por que a coluna foi removida"))
    outros = lz.outros()
    if len(outros):
        with st.expander("Outros contadores"):
            outros = outros.to_frame()
            st.dataframe(outros, width="stretch",
                         column_config=colunas(outros, n="Contagem registrada no processamento"))
