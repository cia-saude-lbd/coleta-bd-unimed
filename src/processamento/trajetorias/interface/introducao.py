"""Textos que explicam o app: aba Introdução e a nota dos grupos acima do filtro de pacientes."""
import re

import streamlit as st

# Um lugar só para o significado de cada grupo (introdução, nota e dica do filtro usam este).
GRUPOS = [
    {"grupo": "cancer", "drg": "sim", "onco": "sim", "sankey": "**sim**",
     "resumo": "Tem câncer (DRG) e sabemos quando (1º evento oncológico = sentinela).",
     "exemplo": "Internou com DRG \"NEOPLASIAS RESPIRATÓRIAS\" e tem uma biópsia de pulmão em "
                "07/03/2019: o sentinela é 07/03/2019.",
     "uso": "Grupo principal da análise. Único que entra no Sankey e que tem "
            "`mes_relativo_sentinela` preenchido."},
    {"grupo": "cancer_sem_data", "drg": "sim", "onco": "não", "sankey": "não",
     "resumo": "Tem câncer (DRG), mas nenhum evento oncológico: não sabemos quando.",
     "exemplo": "Tem DRG \"NEOPLASIA DIGESTIVA\", mas nenhuma quimioterapia, biópsia ou consulta com "
                "oncologista no requisitante — o tratamento pode ter sido antes de 2015 ou com itens "
                "que as regras não reconhecem.",
     "uso": "Fora do Sankey (sem data para alinhar). Muitos pacientes aqui = revisar as regras de "
            "evento oncológico."},
    {"grupo": "onco_sem_drg", "drg": "não", "onco": "sim", "sankey": "não",
     "resumo": "Tem sinais de câncer (evento oncológico), mas nenhum DRG de câncer de pulmão, "
               "próstata ou colorretal.",
     "exemplo": "Fez quimioterapia ambulatorial e nunca internou; ou tratou câncer de mama "
                "(fora dos 3 tipos); ou fez uma biópsia que deu benigna.",
     "uso": "Fora do Sankey. É onde mais se perde câncer de verdade (quem tratou só em "
            "ambulatório não tem DRG)."},
    {"grupo": "controle", "drg": "não", "onco": "não", "sankey": "não",
     "resumo": "Nenhum sinal de câncer nos dados.",
     "exemplo": "Só consultas, exames de rotina e internações por outras causas.",
     "uso": "Base de comparação: a trajetória de quem não tem câncer."},
]
SIGNIFICADO = {g["grupo"]: g["resumo"] for g in GRUPOS}
AJUDA_GRUPO = "\n\n".join(f"**{g}**: {t}" for g, t in SIGNIFICADO.items())


def _pct(n, total):
    return f"{100 * n / total:.1f}%" if total else "-"


def tabela_grupos(contagens, com_exemplo=False):
    """Tabela em markdown dos 4 grupos, com o nº de pacientes do processamento."""
    total = sum(contagens.values())
    cab = "| Grupo | DRG de câncer? | Evento oncológico? | Entra no Sankey? | Pacientes | O que significa |"
    linhas = [cab, "|---|---|---|---|---|---|"]
    for g in GRUPOS:
        n = int(contagens.get(g["grupo"], 0))
        texto = g["resumo"] + (f"<br>*Ex.: {g['exemplo']}*" if com_exemplo else "")
        linhas.append(f"| `{g['grupo']}` | {g['drg']} | {g['onco']} | {g['sankey']} | "
                      f"{n:,} ({_pct(n, total)}) | {texto} |")
    return "\n".join(linhas)


def nota_grupos(contagens):
    """Nota curta acima do filtro de pacientes."""
    with st.expander("O que significa cada grupo?"):
        st.markdown("Cada paciente responde a duas perguntas: **tem internação com DRG de câncer** "
                    "(pulmão, próstata ou colorretal)? e **tem algum evento oncológico** "
                    "(quimioterapia, radioterapia, biópsia, anatomopatológico, consulta com oncologista)? "
                    "As respostas formam 4 grupos:")
        st.markdown(tabela_grupos(contagens, com_exemplo=True), unsafe_allow_html=True)
        st.caption("Explicação completa na aba **Introdução**.")


def termos(padrao):
    """Regex das regras -> trechos legíveis: "ANATOMO.?PATOLOG|\bQT ORAL\b" -> ["ANATOMOPATOLOG", "QT ORAL"]."""
    out = []
    for t in padrao.split("|"):
        t = re.sub(r"\\b|\^|\$", "", t).replace(".?", "").replace(" ?", " ").replace(".*", " … ")
        out.append(t.strip())
    return out


def _lista(padrao):
    return ", ".join(f"`{t}`" for t in termos(padrao))


def _tipo_drg(padroes):
    """["NEOPLASIA.*RESPIRAT", "RESPIRAT.*NEOPLASIA"] -> "`NEOPLASIA` e `RESPIRAT` (em qualquer ordem)"."""
    partes = [t.strip() for t in padroes[0].split(".*")]
    texto = " e ".join(f"`{t}`" for t in partes)
    return texto + (" (em qualquer ordem)" if len(padroes) > 1 else "")


EXEMPLOS_DRG = {"pulmao": "NEOPLASIAS RESPIRATORIAS COM CC",
                "prostata": "NEOPLASIA DO SISTEMA REPRODUTIVO MASCULINO SEM CC/MCC",
                "colorretal": "NEOPLASIA DIGESTIVA COM CC"}
ALCANCE_DRG = {"pulmao": "pulmão, traqueia, brônquios, pleura, mediastino e metástase no pulmão",
               "prostata": "próstata, testículo e pênis",
               "colorretal": "cólon e reto, mas também esôfago, estômago e intestino delgado"}


def regras_cancer(cfg):
    st.subheader("1. Como identificamos quem tem câncer")
    st.markdown("""
Usamos **duas perguntas independentes** para cada paciente:

- **a) Ele tem alguma internação com DRG de câncer?** → diz **quem** tem câncer e **de qual tipo**.
- **b) Ele tem algum evento oncológico?** → diz **quando** (a data do sentinela).

As regras abaixo são as **usadas neste processamento** (vêm do `manifesto.json`). Os textos são
comparados sem acento e em maiúsculas, e cada trecho vale para qualquer palavra que **contenha**
aquele trecho (`QUIMIOTERAP` pega "quimioterapia" e "quimioterápico").
""")

    st.markdown("#### a) DRG de câncer e o tipo do câncer")
    linhas = ["| Tipo | A descrição do DRG precisa ter | Exemplo que entra | O DRG cobre, na prática |",
              "|---|---|---|---|"]
    for tipo, padroes in cfg["canceres_drg"].items():
        linhas.append(f"| **{tipo}** | {_tipo_drg(padroes)} | {EXEMPLOS_DRG.get(tipo, '-')} | "
                      f"{ALCANCE_DRG.get(tipo, '-')} |")
    st.markdown("\n".join(linhas))
    st.markdown(f"""
- **Onde procuramos:** na descrição do grupo DRG Brasil (`dsc_drg_brasil`) e do DRG refinado
  (`dsc_drg_refinado`) de **cada internação** do paciente na view `drg`.
- **Exclusão:** se a descrição tiver {_lista(cfg["excluir_drg"])}, ela **não conta**, mesmo
  falando de neoplasia. Ex.: "DOENÇAS DO PÂNCREAS **EXCETO NEOPLASIA**" e "CIRURGIA UTERINA PARA
  DOENÇAS **NÃO NEOPLÁSICAS**" ficam de fora.
- **Fora dos 3 tipos:** neoplasias de outros órgãos não contam. Ex.: "MASTECTOMIA POR NEOPLASIA"
  (mama) e "NEOPLASIA DO SISTEMA REPRODUTIVO FEMININO".
""")

    st.markdown("#### Como o paciente recebe o tipo")
    st.markdown("""
1. Cada internação do paciente é comparada com as regras de **cada** tipo.
2. Basta **uma** internação de um tipo, em **qualquer data**, para o paciente ser marcado com aquele
   tipo (`cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`).
3. Se as internações caírem em **mais de um tipo**, o paciente fica com todos: `tipo_cancer` mostra
   `pulmao|colorretal`, por exemplo, e ele aparece no filtro de **cada** um desses tipos.
4. O tipo vem **só do DRG**: o evento oncológico (abaixo) não muda nem confirma o tipo.
""")

    st.markdown("#### b) Evento oncológico")
    tipos = ", ".join(f"`{t.lower()}`" for t in cfg["tipos_evento"])
    st.markdown(f"""
Primeiro, só viram **evento** os itens clínicos do tipo {tipos}. Material, medicamento, taxa e
diária ficam de fora — **a não ser que sejam oncológicos** (ex.: um quimioterápico faturado como
medicamento continua).

Um evento é **oncológico** quando:

- **o procedimento contém** {_lista(cfg["padrao_oncologico"])};
- **ou a especialidade** de quem pediu contém {_lista(cfg["especialidades_oncologicas"])};
- **e o procedimento não contém** {_lista(cfg["excluir_oncologico"])}.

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
O **sentinela** é o **1º evento oncológico** (o mais antigo) de um paciente que **tem DRG de câncer**.
A data dele é tratada como a data do diagnóstico, e o rótulo dele (ex.: `biopsia`,
`quimioterapia`) é o `sentinela_evento`. Quem não tem DRG de câncer não tem sentinela, mesmo com
eventos oncológicos.
""")


def introducao(man):
    cfg = man["config"]
    grupos = man.get("grupos", {})
    st.header("Trajetórias de pacientes — como ler este app")
    st.markdown(f"""
Este app mostra a **trajetória de cada paciente**: todos os atendimentos clínicos (consultas,
exames, procedimentos) registrados na view **requisitante** entre **{cfg['data_inicio'][:4]} e
{cfg['data_fim'][:4]}**, em ordem de data. Ao todo, **{man.get('n_pacientes', 0):,} pacientes** e
**{man.get('n_eventos', 0):,} eventos**.

O foco é o **câncer de pulmão, próstata e colorretal**: o que aconteceu com o paciente nos
meses **antes** do diagnóstico.
""")

    regras_cancer(cfg)

    st.subheader("2. Os quatro grupos de pacientes")
    st.markdown(tabela_grupos(grupos, com_exemplo=True), unsafe_allow_html=True)
    st.markdown("")
    for g in GRUPOS:
        st.markdown(f"- **`{g['grupo']}`** — {g['uso']}")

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
- **DRG só existe para quem internou.** Câncer tratado só em ambulatório cai em `onco_sem_drg`.
- **O sentinela não é o diagnóstico real**, e sim o 1º evento oncológico **visto nos dados**. Se o
  paciente já tratava antes de 2015, o sentinela cai no começo dos dados e não há histórico antes.
- **Não há diagnóstico (CID) nos eventos usados**, nem resultado de exame: "glicemia" é o exame
  pedido, não o valor.
""")

    st.subheader("5. As abas")
    st.markdown("""
| Aba | Para quê |
|---|---|
| **Sankey** | Caminho dos pacientes do grupo `cancer` nos meses antes do sentinela. Filtre por período (0–3, 3–6, 6–12 e 12–24 meses antes) e pelo evento sentinela; cada caixa se limpa sozinha, ou todas com "Limpar filtros" |
| **Paciente** | Escolha um paciente: gráfico da trajetória com as **comorbidades logo abaixo, no mesmo eixo de tempo** (e o sentinela destacado nos dois), eventos e ficha (cadastro, endereços, DRG, comorbidades) |
| **Limpeza dos dados** | O que foi descartado ou ajustado entre a view requisitante e os eventos finais |

Passe o mouse no **cabeçalho de qualquer tabela** para ver o que cada coluna significa.
""")


def guia_sankey():
    """Explicação no topo da aba Sankey."""
    with st.expander("Como usar e como ler o Sankey", expanded=False):
        st.markdown("""
#### O que ele mostra
O caminho dos pacientes do grupo **`cancer`** (os que têm sentinela) nos **24 meses antes do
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
  **sem evento** e **demais eventos**.
- Leia **da esquerda para a direita**: dos 24 meses antes até o diagnóstico.

#### Controles
| Controle | O que faz |
|---|---|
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

