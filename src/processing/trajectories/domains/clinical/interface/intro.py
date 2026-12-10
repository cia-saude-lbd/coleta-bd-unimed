"""Textos que explicam o app (mostrados ao usuário, em português): aba Introdução e a nota dos
grupos acima do filtro de paciente."""
import re

import streamlit as st

from trajectories.core.formatting import br_number, thousands

# Um só lugar para o significado de cada grupo (introdução, nota e tooltip do filtro usam isto).
GROUP_TABLE = [
    {"group": "cancer_com_sentinela", "drg": "sim", "onco": "sim (ou CID)", "sankey": "**sim**",
     "summary": "Tem câncer (DRG ou CID) e sabemos quando: o sentinela é o que vier primeiro entre o "
               "1º CID de câncer e o 1º evento oncológico.",
     "example": "Internou com DRG \"NEOPLASIAS RESPIRATÓRIAS\" e tem uma biópsia de pulmão em "
                "07/03/2019: o sentinela é 07/03/2019. Se um atendimento de 01/02/2019 já tinha CID "
                "C34.9, o sentinela passa a ser 01/02/2019 (\"CID de câncer\").",
     "use": "Grupo principal da análise. Único que entra no Sankey e que tem "
            "`mes_relativo_sentinela` preenchido."},
    {"group": "cancer_sem_sentinela", "drg": "sim", "onco": "não", "sankey": "não",
     "summary": "Tem DRG de câncer, mas nenhum CID de câncer nem evento oncológico: não há **data de "
               "sentinela** (não sabemos quando o câncer começou). Os eventos do paciente existem "
               "normalmente.",
     "example": "Tem DRG \"NEOPLASIA DIGESTIVA\", mas nenhuma quimioterapia, biópsia ou consulta com "
                "oncologista no requisitante — o tratamento pode ter sido antes de 2015 ou com itens "
                "que as regras não reconhecem.",
     "use": "Fora do Sankey (sem data para alinhar). Muitos pacientes aqui = revisar as regras de "
            "evento oncológico."},
    {"group": "onco_sem_diagnostico", "drg": "não", "onco": "sim", "sankey": "não",
     "summary": "Tem sinais de câncer (evento oncológico), mas nenhum DRG nem CID de câncer de pulmão, "
               "próstata ou colorretal.",
     "example": "Tratou câncer de mama (fora dos 3 tipos); ou fez quimioterapia ambulatorial sem CID "
                "preenchido; ou fez uma biópsia que deu benigna.",
     "use": "Fora do Sankey. É onde mais se perde câncer de verdade (quem tratou só em "
            "ambulatório não tem DRG, e o CID quase nunca vem no ambulatório)."},
    {"group": "sem_sinal_cancer", "drg": "não", "onco": "não", "sankey": "não",
     "summary": "Nenhum sinal de câncer nos dados.",
     "example": "Só consultas, exames de rotina e internações por outras causas.",
     "use": "Base de comparação: a trajetória de quem não tem câncer."},
]
MEANING = {g["group"]: g["summary"] for g in GROUP_TABLE}
GROUP_HELP = "\n\n".join(f"**{g}**: {t}" for g, t in MEANING.items())


def _pct(n, total):
    return br_number(100 * n / total, 1, suffix="%") if total else "-"


def groups_table(counts, with_example=False):
    """Tabela markdown dos 4 grupos, com o número de pacientes do processamento."""
    total = sum(counts.values())
    header = "| Grupo | DRG ou CID de câncer? | Evento oncológico? | Entra no Sankey? | Pacientes | O que significa |"
    lines = [header, "|---|---|---|---|---|---|"]
    for g in GROUP_TABLE:
        n = int(counts.get(g["group"], 0))
        text = g["summary"] + (f"<br>*Ex.: {g['example']}*" if with_example else "")
        lines.append(f"| `{g['group']}` | {g['drg']} | {g['onco']} | {g['sankey']} | "
                     f"{thousands(n)} ({_pct(n, total)}) | {text} |")
    return "\n".join(lines)


def groups_note(counts):
    """Nota curta acima do filtro de paciente."""
    with st.expander("O que significa cada grupo?"):
        st.markdown("Cada paciente responde a duas perguntas: **tem DRG ou CID de câncer** "
                    "(pulmão, próstata ou colorretal)? e **tem algum evento oncológico** "
                    "(quimioterapia, radioterapia, biópsia, anatomopatológico, consulta com oncologista)? "
                    "As respostas formam 4 grupos:")
        st.markdown(groups_table(counts, with_example=True), unsafe_allow_html=True)
        st.caption("Explicação completa na aba **Introdução**.")


def terms(pattern):
    """Regex das regras -> trechos legíveis: "ANATOMO.?PATOLOG|\bQT ORAL\b" -> ["ANATOMOPATOLOG", "QT ORAL"]."""
    out = []
    for t in pattern.split("|"):
        t = re.sub(r"\\b|\^|\$", "", t).replace(".?", "").replace(" ?", " ").replace(".*", " … ")
        out.append(t.strip())
    return out


def _list(pattern):
    return ", ".join(f"`{t}`" for t in terms(pattern))


def _drg_type(patterns):
    """["NEOPLASIA.*RESPIRAT", "RESPIRAT.*NEOPLASIA"] -> "`NEOPLASIA` e `RESPIRAT` (em qualquer ordem)"."""
    parts = [t.strip() for t in patterns[0].split(".*")]
    text = " e ".join(f"`{t}`" for t in parts)
    return text + (" (em qualquer ordem)" if len(patterns) > 1 else "")


DRG_EXAMPLES = {"pulmao": "NEOPLASIAS RESPIRATORIAS COM CC",
                "prostata": "NEOPLASIA DO SISTEMA REPRODUTIVO MASCULINO SEM CC/MCC",
                "colorretal": "NEOPLASIA DIGESTIVA COM CC"}
DRG_SCOPE = {"pulmao": "pulmão, traqueia, brônquios, pleura, mediastino e metástase no pulmão",
               "prostata": "próstata, testículo e pênis",
               "colorretal": "cólon e reto, mas também esôfago, estômago e intestino delgado"}
# Versão legível dos padrões de cid_cancers (config/rules.py), por tipo.
CID_CODES = {"pulmao": ("C34", "D02.2, D38.1"),
               "prostata": ("C61", "D07.5, D40.0"),
               "colorretal": ("C18, C19, C20, C21", "D01.0 a D01.3, D37.3 a D37.5")}


def cancer_rules(cfg):
    st.subheader("1. Como identificamos quem tem câncer")
    st.markdown("""
Usamos **três sinais** para cada paciente:

- **a) Ele tem alguma internação com DRG de câncer?** → diz **quem** tem câncer e **de qual tipo**.
- **b) Ele tem algum atendimento com CID de câncer?** → também diz **quem** e **de qual tipo**, e
  ainda **desde quando** (a data do atendimento).
- **c) Ele tem algum evento oncológico?** → diz **quando** (a data do sentinela).

Tem câncer quem tem **DRG ou CID** de um dos 3 tipos. Quem tem os dois é **um paciente só**:
a coluna `fonte_cancer` diz de onde veio (`drg`, `cid` ou `drg+cid`).

As regras abaixo são as **usadas neste processamento** (vêm do `manifesto.json`). Os textos são
comparados sem acento e em maiúsculas, e cada trecho vale para qualquer palavra que **contenha**
aquele trecho (`QUIMIOTERAP` pega "quimioterapia" e "quimioterápico").
""")

    st.markdown("#### a) DRG de câncer e o tipo do câncer")
    lines = ["| Tipo | A descrição do DRG precisa ter | Exemplo que entra | O DRG cobre, na prática |",
              "|---|---|---|---|"]
    for kind, patterns in cfg["canceres_drg"].items():
        lines.append(f"| **{kind}** | {_drg_type(patterns)} | {DRG_EXAMPLES.get(kind, '-')} | "
                     f"{DRG_SCOPE.get(kind, '-')} |")
    st.markdown("\n".join(lines))
    st.markdown(f"""
- **Onde procuramos:** na descrição do grupo DRG Brasil (`dsc_drg_brasil`) e do DRG refinado
  (`dsc_drg_refinado`) de **cada internação** do paciente na view `drg`.
- **Exclusão:** se a descrição tiver {_list(cfg["excluir_drg"])}, ela **não conta**, mesmo
  falando de neoplasia. Ex.: "DOENÇAS DO PÂNCREAS **EXCETO NEOPLASIA**" e "CIRURGIA UTERINA PARA
  DOENÇAS **NÃO NEOPLÁSICAS**" ficam de fora.
- **Fora dos 3 tipos:** neoplasias de outros órgãos não contam. Ex.: "MASTECTOMIA POR NEOPLASIA"
  (mama) e "NEOPLASIA DO SISTEMA REPRODUTIVO FEMININO".
""")

    st.markdown("#### b) CID de câncer")
    lines = ["| Tipo | Câncer (primário) | In situ / comportamento incerto |", "|---|---|---|"]
    for kind in cfg.get("canceres_cid", {}):
        primary, uncertain = CID_CODES.get(kind, ("-", "-"))
        lines.append(f"| **{kind}** | {primary} | {uncertain} |")
    st.markdown("\n".join(lines))
    views = " e ".join(f"**{v}**" for v in cfg.get("views_cid", ()))
    st.markdown(f"""
- **Onde procuramos:** no CID do atendimento (`id_diag_cid`) de **cada linha** das views {views}
  — a mesma lista para o processamento clínico e o de custo. (`cod_cid` vem sempre vazio.)
- **Data:** a do 1º atendimento com CID daquele tipo (`cid_pulmao_data`, …).
- **Outros cânceres:** CID de neoplasia de outro órgão ou de metástase (ex.: C78.0, metástase no
  pulmão; C50, mama) **não** dá câncer ao paciente; só marca `cid_outro_cancer`.
- **Cobertura:** o CID vem em cerca de 1 de cada 5 linhas do requisitante e 2 de cada 5 do
  executante, quase sempre em internação e pronto atendimento.
""")

    st.markdown("#### Como o paciente recebe o tipo")
    st.markdown("""
1. Cada internação (DRG) e cada atendimento com CID são comparados com as regras de **cada** tipo.
2. Basta **um** DRG ou **um** CID de um tipo, em **qualquer data**, para o paciente ser marcado com
   aquele tipo (`cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`).
3. Se caírem em **mais de um tipo**, o paciente fica com todos: `tipo_cancer` mostra
   `pulmao|colorretal`, por exemplo, e ele aparece no filtro de **cada** um desses tipos.
4. O tipo vem **só do DRG e do CID**: o evento oncológico (abaixo) não muda nem confirma o tipo.
""")

    st.markdown("#### c) Evento oncológico")
    types = ", ".join(f"`{t.lower()}`" for t in cfg["tipos_evento"])
    st.markdown(f"""
Primeiro, só viram **evento** os itens clínicos do tipo {types}. Material, medicamento, taxa e
diária ficam de fora — **a não ser que sejam oncológicos** (ex.: um quimioterápico faturado como
medicamento continua).

Um evento é **oncológico** quando:

- **o procedimento contém** {_list(cfg["padrao_oncologico"])};
- **ou a especialidade** de quem pediu contém {_list(cfg["especialidades_oncologicas"])};
- **e o procedimento não contém** {_list(cfg["excluir_oncologico"])}.

| Procedimento (especialidade) | Oncológico? | Por quê |
|---|---|---|
| BIOPSIA PROSTATICA - MAIS DE 8 FRAGMENTOS | sim | contém `BIOPSIA` |
| ABIRATERONA 250MG VO COMP **QT ORAL** | sim | contém `QT ORAL` (medicamento oncológico) |
| ZOLADEX DEPOT 3,6 MG (pedido por ONCOLOGIA CLÍNICA) | sim | especialidade oncológica |
| ANTIBIOGRAMA (... ANTIBIÓTICOS E **QUIMIOTERÁPICOS**) | não | antibiograma: "quimioterápico" aqui é antibiótico |
| COLONOSCOPIA **COM OU SEM BIOPSIA** | não | exame de rotina, a biópsia é só possível |
| ENDOSCOPIA COM BIÓPSIA E TESTE DE **UREASE** | não | pesquisa de H. pylori |
""")

    st.markdown("#### O sentinela")
    st.markdown("""
O **sentinela** de um paciente que **tem câncer (DRG ou CID)** é **o que vier primeiro**:

- o **1º atendimento com CID** de um dos 3 tipos → `sentinela_evento` = `CID de câncer`;
- o **1º evento oncológico** → `sentinela_evento` é o rótulo dele (ex.: `biopsia`, `quimioterapia`).

Na mesma data, vale o evento oncológico (diz mais sobre o que foi feito). A data do sentinela é
tratada como a data do diagnóstico, e `sentinela_origem` diz de onde ela veio. Quem não tem DRG nem
CID de câncer não tem sentinela, mesmo com eventos oncológicos.
""")


def intro(man):
    cfg = man["config"]
    groups = man.get("grupos", {})
    st.header("Trajetórias de pacientes — como ler este app")
    st.markdown(f"""
Este app mostra a **trajetória de cada paciente**: todos os atendimentos clínicos (consultas,
exames, procedimentos) registrados na view **requisitante** entre **{cfg['data_inicio'][:4]} e
{cfg['data_fim'][:4]}**, em ordem de data. Ao todo, **{thousands(man.get('n_pacientes', 0))} pacientes** e
**{thousands(man.get('n_eventos', 0))} eventos**.

O foco é o **câncer de pulmão, próstata e colorretal**: o que aconteceu com o paciente nos
meses **antes** do diagnóstico.
""")

    cancer_rules(cfg)

    st.subheader("2. Os quatro grupos de pacientes")
    st.markdown(groups_table(groups, with_example=True), unsafe_allow_html=True)
    st.markdown("")
    for g in GROUP_TABLE:
        st.markdown(f"- **`{g['group']}`** — {g['use']}")

    st.subheader("3. Como ler as datas")
    st.markdown("""
Na tabela de eventos do paciente, **`mes_relativo_sentinela`** diz em que mês, em relação ao
sentinela, cada evento aconteceu:

| Valor | Significado |
|---|---|
| -3 | 3º mês antes do sentinela |
| -1 | nos 30 dias antes do sentinela |
| **0** | do dia do sentinela até 30 dias depois |
| 2 | 2º mês depois (ex.: quimioterapia após o diagnóstico) |

Os períodos do Sankey usam a mesma conta: "0 a 3 meses antes" (-3 a 0m) = os meses -3, -2 e -1.
""")

    st.markdown("""
**No Sankey**, cada coluna é um período antes do sentinela e o paciente aparece pelo evento que
mais teve naquele período. Como usar, como ler e o que é cada caixa: veja **"Como usar e como ler
o Sankey"**, no topo da aba Sankey.
""")

    st.subheader("4. Cuidados ao interpretar")
    st.markdown("""
- **O tipo de câncer é aproximado.** O DRG agrupa por sistema do corpo, não por órgão:
  "neoplasia digestiva" inclui esôfago e estômago (colorretal fica superestimado);
  "respiratória" inclui pleura e metástase no pulmão; "reprodutor masculino" inclui testículo.
- **DRG só existe para quem internou, e o CID quase só vem em internação e pronto atendimento.**
  Câncer tratado só em ambulatório, sem CID, cai em `onco_sem_diagnostico`.
- **O CID é o informado na cobrança**, não um laudo: pode ser de suspeita (por isso os de
  comportamento incerto entram) e pode faltar.
- **O sentinela não é o diagnóstico real**, e sim o 1º sinal **visto nos dados**. Se o paciente já
  tratava antes de 2015, o sentinela cai no começo dos dados e não há histórico antes.
- **Não há resultado de exame**: "glicemia" é o exame pedido, não o valor.
""")

    st.subheader("5. As abas")
    st.markdown("""
| Aba | Para quê |
|---|---|
| **Sankey** | Caminho dos pacientes do grupo `cancer_com_sentinela` nos meses antes do sentinela. Filtre por período (0–3, 3–6, 6–12 e 12–24 meses antes) e pelo evento sentinela; cada caixa se limpa sozinha, ou todas com "Limpar filtros" |
| **Paciente** | Escolha um paciente: gráfico da trajetória com as **comorbidades logo abaixo, no mesmo eixo de tempo** (e o sentinela destacado nos dois), eventos e ficha (cadastro, DRG, comorbidades) |
| **Limpeza dos dados** | O que foi descartado ou ajustado entre a view requisitante e os eventos finais |

Passe o mouse no **cabeçalho de qualquer tabela** para ver o que cada coluna significa.
""")


def sankey_guide():
    """Explicação no topo da aba Sankey."""
    with st.expander("Como usar e como ler o Sankey", expanded=False):
        st.markdown("""
#### O que ele mostra
O caminho dos pacientes do grupo **`cancer_com_sentinela`** (os que têm sentinela) nos **24 meses antes do
diagnóstico**: que atendimentos eles tiveram, período a período, até o evento sentinela.

#### Como é montado
1. Para cada paciente, os eventos são separados em **4 períodos antes do sentinela**: 12 a 24,
   6 a 12, 3 a 6 e 0 a 3 meses antes. A última coluna é o **evento sentinela** (biópsia,
   quimioterapia…).
2. Em cada período, o paciente é representado por **um único evento**: o que ele mais teve
   naquele período (ex.: 5 hemogramas e 1 tomografia → hemograma). Em caso de empate, vale a ordem
   alfabética.
3. Em cada coluna aparecem os eventos principais mais comuns (controle **"Eventos por janela"**);
   os demais viram **demais eventos**. Quem não teve nada no período fica em **sem evento**.
4. As **faixas** ligam colunas vizinhas: cada faixa é um grupo de pacientes que passou de um evento
   principal, num período, para outro, no período seguinte.

#### Como ler
- **Altura** de uma caixa ou faixa = **nº de pacientes**. Passe o mouse para ver o número e o %.
- **Cor** = o evento: o mesmo evento tem a mesma cor em todas as colunas; as cinzas são
  **sem evento** e **demais eventos**. Por categoria, cada uma tem a sua cor fixa.
- Leia **da esquerda para a direita**: dos 24 meses antes até o diagnóstico.

#### Controles
| Controle | O que faz |
|---|---|
| **Mostrar por** | **rótulo** (cada tipo de evento) ou **categoria** (os rótulos juntados nos 10 grupos de grupos: consultas ambulatoriais, exames laboratoriais, exames de imagem, procedimentos oncologicos, internacao, cirurgias, outros exames, servicos complementares, medicamentos e materiais). Por categoria, os filtros, o "esconder" e as tabelas também são por categoria. Por rótulo, as tabelas e a dica de cada caixa mostram a categoria do rótulo |
| **Câncer** | Só pacientes de um tipo (pulmão, próstata, colorretal) ou todos |
| **Eventos por janela** | Quantos eventos aparecem com caixa própria em cada coluna (e em cada tabela) |
| **Esconder eventos do Sankey** | Tira eventos muito comuns (ex.: "outros: servico complementar", hemograma) para os outros aparecerem |
| **Evento sentinela** | Só pacientes cujo sentinela foi um evento (uma escolha por vez) |
| **0 a 3 … 12 a 24 meses antes** | Só pacientes que **tiveram** o evento naquele período (mesmo que não tenha sido o principal). Vários eventos = precisa ter tido **todos** |
| **Limpar filtros** | Zera o sentinela e todos os períodos; o "x" de uma caixa limpa só ela |

Abaixo do gráfico, **uma tabela por período** mostra os eventos que mais pacientes do filtro
atual tiveram, com nº e %. Diferente do gráfico, ela conta **todo** evento que o paciente teve,
não só o principal.

#### Exemplo de uso
*"Quem foi diagnosticado por biópsia fez tomografia nos 3 meses antes? E antes disso?"*
1. Em **Evento sentinela**, escolha `biopsia`.
2. Em **0 a 3 meses antes**, escolha `tomografia`.
3. Veja quantos pacientes restam e, no gráfico e nas tabelas, o que eles tiveram de 3 a 24 meses
   antes.

#### Cuidados
- O gráfico mostra **só o evento principal** de cada período; as tabelas mostram tudo.
- Pacientes que já tratavam câncer no início dos dados (2015) aparecem como **sem evento** nos
  períodos antes do sentinela, porque não há histórico deles antes.
- Os períodos contam a partir do **sentinela**, que é o 1º evento oncológico visto nos dados, não o
  diagnóstico confirmado (ver aba **Introdução**).
""")

