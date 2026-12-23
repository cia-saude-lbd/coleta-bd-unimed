"""Textos que explicam as abas do impacto dos prestadores (PP2) no app de custo (mostrados ao usuário, em
português) e o que é cada coluna dessas abas."""
import streamlit as st

PP2 = ("Qual é o impacto da variabilidade entre prestadores (profissionais e instituições) no custo de "
       "internação e no manejo anual desses pacientes?")

VIEWS_TEXT = """
| Visão | Quem é o prestador | De onde vem |
|---|---|---|
| **Profissional** | quem **pediu** o procedimento (médico cooperado ou não) | view requisitante (os mesmos procedimentos das outras abas) |
| **Instituição** | quem **recebeu** o pagamento (laboratório, clínica, hospital, sociedade civil...) | view recebedor |

As duas visões **não somam o mesmo total**: o recebedor não traz os honorários pagos direto ao médico
cooperado (cobre ~1/4 do custo do requisitante) e tem quantidade (custo = valor x quantidade; estorno
desconta). Nas duas, o custo é **corrigido pela inflação** do mês do atendimento (IPCA, fator 1 em
jan/2015), como nas outras abas.
"""

COLUMN_HELP = {
    "visao": "Profissional (requisitante: quem pediu) ou instituição (recebedor: quem recebeu o pagamento)",
    "recorte": "Dois filtros em cascata. O paciente: todos (geral), não internado ou internado (teve alguma "
               "internação). Do internado, o item: feito durante uma internação dele ou fora dela",
    "razao_internado_nao_internado": "Custo médio por paciente do internado ÷ o do não internado: 2 = o "
                                     "paciente internado custa o dobro no procedimento",
    "razao_na_fora_internacao": "No paciente internado: custo médio por paciente dos itens feitos na internação "
                                "÷ o dos itens feitos fora dela. 2 = na internação custa o dobro",
    "janela_meses": "Tamanho da janela, em meses, a partir do início da 1ª internação",
    "posicao": "Posição do prestador no ranking do custo médio por paciente no procedimento: 1 = o mais caro",
    "n_prestadores": "Nº de prestadores que fizeram o procedimento (no período, câncer e recorte)",
    "n_pacientes": "Nº de pacientes com câncer que fizeram o procedimento",
    "custo_total": "Soma do custo do procedimento (corrigido pela inflação), em R$",
    "custo_medio_paciente": "Custo total ÷ nº de pacientes: quanto, em média, o procedimento custou por "
                            "paciente",
    "desvio_padrao_paciente": "Desvio padrão do custo entre os pacientes do prestador (vazio com 1 paciente)",
    "custo_medio_item": "Custo total ÷ nº de itens: o PREÇO médio de cada item",
    "itens_por_paciente": "Nº de itens ÷ nº de pacientes: a QUANTIDADE média de itens por paciente",
    "n_itens": "Nº de itens (linhas) cobrados",
    "cv_entre_prestadores": "Coeficiente de variação entre os prestadores: desvio do custo médio por paciente "
                            "÷ a média entre eles. 0 = todos iguais; 0,5 = variam 50% em torno da média",
    "razao_p90_p10": "Prestadores do procedimento ordenados pelo custo médio por paciente: o valor do percentil "
                     "90 (só 10% dos prestadores custam mais) ÷ o do percentil 10 (só 10% custam menos). 1 = "
                     "todos iguais; 3 = os caros custam 3x os baratos. Não usa o mais caro nem o mais barato, "
                     "para um prestador isolado não mudar a medida",
    "media_entre_prestadores": "Média, entre os prestadores, do custo médio por paciente de cada um",
    "mediana_entre_prestadores": "Mediana, entre os prestadores, do custo médio por paciente de cada um",
    "desvio_entre_prestadores": "Desvio padrão, entre os prestadores, do custo médio por paciente de cada um",
    "tipo_prestador": "Tipo do prestador (médico cooperado, hospital, laboratório...)",
    "especialidade": "Especialidade mais frequente do prestador",
    "internados": "Nº de pacientes com alguma internação",
    "pct_internados": "% dos pacientes com alguma internação",
    "internacoes": "Nº de internações (dias seguidos com item no local \"INTERNACAO EM HOSPITAL\")",
    "mediana_dias_internado": "Mediana, entre os internados, do total de dias internado",
    "pacientes_janela_completa": "Internados com a janela inteira dentro dos dados (os que entram na janela)",
    "custo_medio_janela": "Custo médio por paciente na janela a partir da 1ª internação (todos os itens com "
                          "valor do requisitante)",
    "mediana_custo_janela": "Mediana do custo por paciente na janela a partir da 1ª internação",
    "pacientes": "Nº de pacientes",
    "pct": "% dos pacientes do filtro atual",
}


SIDE_LABEL = {"nao_internado": "do paciente não internado", "internado": "do paciente internado",
              "na_internacao": "do internado, nos itens feitos na internação",
              "fora_internacao": "do internado, nos itens feitos fora da internação"}


def cut_help(column, labels=SIDE_LABEL):
    """Descrição das colunas da comparação com o sufixo de um recorte no fim (ex.: cv_na_internacao)."""
    for cut, label in labels.items():
        if column == f"n_prestadores_{cut}":
            return f"Nº de prestadores {label}"
        if column == f"n_pacientes_{cut}":
            return f"Nº de pacientes {label}"
        if column == f"custo_medio_paciente_{cut}":
            return f"Custo médio por paciente {label}"
        if column == f"cv_{cut}":
            return f"Coeficiente de variação entre prestadores {label}"
    return None


TAB_NAMES = {"variability": "Variabilidade entre prestadores", "providers": "Prestador × procedimento"}


def tab_purpose(tab):
    """Topo das abas Variabilidade e Prestador × procedimento (sempre aberto): os filtros são os mesmos, mas
    cada aba responde uma pergunta. `tab`: "variability" ou "providers"."""
    here, other = TAB_NAMES[tab], TAB_NAMES["providers" if tab == "variability" else "variability"]
    head = {k: f"**{v}**" + (" (esta aba)" if k == tab else "") for k, v in TAB_NAMES.items()}
    with st.container(border=True):
        st.markdown(f"""
**Você está em: {here}.** Os filtros do topo são os mesmos de **{other}**, mas as duas abas respondem
perguntas diferentes:

| | {head["variability"]} | {head["providers"]} |
|---|---|---|
| **Uma linha por** | **procedimento** | **prestador**, de um procedimento escolhido |
| **Pergunta** | Em **quais procedimentos** o custo por paciente mais muda de um prestador para outro? | Neste procedimento, **quais prestadores** são mais caros, e é por preço ou por quantidade? |
| **Mostra** | CV e razão p90/p10 entre os prestadores; paciente internado x não internado; itens na x fora da internação | o ranking dos prestadores, o custo por item x os itens por paciente e a tabela de cada prestador |

**Como usar as duas:** na **Variabilidade**, ache um procedimento com CV alto. Depois, escolha esse
procedimento em **Prestador × procedimento** para ver quem são os prestadores e de onde vem a diferença.
""")


def variability_guide(window_months):
    with st.expander("Como usar e como ler a variabilidade entre prestadores", expanded=False):
        st.markdown(f"""
**Pergunta (PP2):** *{PP2}*

#### O que é comparado
Para cada **procedimento** (código `cod_prod_med`), o **custo médio por paciente** de cada prestador
(o custo total que o prestador teve com o procedimento ÷ os pacientes que ele atendeu). A variabilidade é
o quanto esse custo médio **muda de um prestador para outro**, no mesmo procedimento, período e câncer.
Só pacientes com câncer de pulmão, próstata ou colorretal.

{VIEWS_TEXT}

#### Duas análises (internação)
A internação é mais cara, então a mesma variabilidade pode ter duas leituras:

1. **Sem separar** (colunas sem sufixo): o impacto com todos os pacientes e todos os itens juntos.
2. **Separando**, em dois filtros em cascata:

| Paciente | Item | Colunas |
|---|---|---|
| não internado | (todos) | `..._nao_internado` |
| internado | todos os itens | `..._internado` |
| internado | feitos **na** internação | `..._na_internacao` |
| internado | feitos **fora** da internação (o ambulatório de quem já foi internado) | `..._fora_internacao` |

As **razões** comparam o custo médio por paciente: **internado ÷ não internado** e, no internado, **na
internação ÷ fora**.

A aba tem **três partes**, cada uma com a sua tabela: **todos os pacientes** (a variabilidade em si: CV e
p90/p10), depois os dois gráficos, porque são duas comparações diferentes:
1. **O paciente** (todos × não internado × internado): cada paciente com todos os itens. Responde se o
   paciente que teve internação custa mais.
2. **Só o internado** (todos os itens × na internação × fora): os itens do **mesmo** paciente divididos em
   dois pedaços. Cada pedaço é só uma parte do custo dele, então pode ficar bem abaixo de "todos os itens"
   (a consulta em consultório quase nunca cai num dia de internação). Na × fora só faz sentido nos
   procedimentos feitos nos dois lugares (TC, PET, radioterapia).

Embaixo de cada gráfico, a tabela com só as colunas dele, os dois lados juntos: o custo médio e a razão,
depois os pacientes, os prestadores e o CV de cada lado.

Se o CV do geral é alto, mas o de cada recorte é baixo, a variabilidade vem de **misturar** pacientes e
itens diferentes (prestadores que atendem mais internados parecem mais caros), não do prestador.

#### As medidas
| Medida | Como ler |
|---|---|
| **CV entre prestadores** | 0 = todos iguais; 0,5 = os prestadores variam 50% em torno da média |
| **p90/p10** | o custo médio dos mais caros (percentil 90) ÷ o dos mais baratos (percentil 10) |
| **razão** | custo médio de um lado ÷ o do outro: 2 = custa o dobro na internação |

#### Períodos
- **ano** e **mês**: pelo ano (mês) do atendimento. O último ano dos dados pode ser **parcial**. A
  comparação é sempre **entre os prestadores dentro de um período**: no mensal, escolha o **mês** (um por
  vez), e não se compara um mês com outro.
- **{window_months} meses após a 1ª internação**: só os pacientes internados, do início da 1ª internação
  (a sentinela de internação) até {window_months} meses depois, e só quem tem a janela inteira nos dados.

#### Cuidados
- Prestador com **poucos pacientes** tem custo médio instável: use **Mín. de prestadores** e olhe
  `n_pacientes`.
- Taxa e diária **não têm valor** nos dados. Medicamento e material só têm custo (o **imputado**: preço
  público × quantidade da executante) na visão do **profissional**, e só se o impacto foi processado
  depois do `cost impute`; na **instituição** (recebedor) continuam sem valor. Por isso o custo da
  internação está subestimado.
""")


def providers_guide():
    with st.expander("Como ler: preço x quantidade", expanded=False):
        st.markdown(f"""
Cada ponto é um **prestador** do procedimento escolhido. O custo médio por paciente se divide em duas
partes:

> **custo médio por paciente** = **custo médio por item** (o preço) × **itens por paciente** (a quantidade)

| Se o prestador X é mais caro que o Y e... | então a diferença é de |
|---|---|
| o **custo médio por item** é parecido, mas X faz **mais itens por paciente** | **quantidade** (manejo: X pede/faz mais) |
| os **itens por paciente** são parecidos, mas o **custo médio por item** de X é maior | **preço** (X cobra mais por item) |

O gráfico é de **x e y**, e **cada ponto é um prestador**:
- **eixo horizontal (x) = quantidade**: itens por paciente. Mais à direita = faz mais itens por paciente;
- **eixo vertical (y) = preço**: custo médio por item. Mais alto = cobra mais por item;
- **tamanho** = nº de pacientes do prestador.

As **duas linhas tracejadas não são pontos**: são as **medianas** de todos os prestadores com o mínimo de
pacientes (o valor está escrito em cada uma). Elas dividem o gráfico em 4 partes:

| Onde está o ponto | O prestador... |
|---|---|
| à direita da linha vertical | faz **mais itens** por paciente que a maioria |
| acima da linha horizontal | cobra **mais por item** que a maioria |
| à direita e acima | as duas coisas |

Em procedimento de **valor de tabela** (ex.: a consulta do profissional, R$ 113,04 na tabela), o preço é o
mesmo para todos e a diferença entre os prestadores é só de **quantidade**. Aí, no lugar do preço x
quantidade, aparece **uma barra por prestador** (na mesma faixa dos mais caros), com o comprimento = itens
por paciente. Na **instituição** (recebedor) o preço costuma variar, porque cada uma tem o seu contrato.
Como o custo é corrigido pela inflação, no **mês** o preço de tabela é igual para todos; no **ano** e na
**janela** ele muda um pouco conforme o mês em que cada prestador fez os itens (por isso, aí, as barras
aparecem menos: o preço por item já não é exatamente o mesmo).

Um procedimento comum (ex.: consulta) tem milhares de prestadores, e o gráfico vira uma nuvem. Por isso ele
mostra uma **faixa do ranking** do custo médio por paciente: por padrão os **50 mais caros**. Mova a faixa
para ver os seguintes (51 a 100...) ou os mais baratos (o fim do ranking). Compare a faixa com o tracejado:
os mais caros estão à direita (fazem mais itens) ou acima (cobram mais por item)?

{VIEWS_TEXT}
""")


def hospitalization_guide(window_months):
    with st.expander("Como são definidas as internações", expanded=False):
        st.markdown(f"""
- **Internação** = os dias com itens no local de atendimento **"INTERNACAO EM HOSPITAL"**
  (`dsc_tipo_local_atend`), na view requisitante. Dias próximos do mesmo paciente (até 1 dia sem item entre
  eles) são a mesma internação. Nunca pela guia (`id_solic`): uma guia ambulatorial com UTI virava uma
  internação longa.
- As datas são de **cobrança**, não de alta: início, fim e dias são aproximados.
- **Sentinela de internação** = a **1ª internação** do paciente. A janela começa no início dela e vai até
  **{window_months} meses** depois; só entra quem tem a janela inteira dentro dos dados.
- **Custo na janela** = todos os itens com valor do requisitante do paciente na janela (não só os do
  câncer).
""")


def sankey_guide(windows):
    with st.expander("Como usar e como ler o Sankey dos prestadores", expanded=False):
        st.markdown(f"""
Cada **coluna** é um período em volta da **1ª internação** do paciente: {", ".join(f"**{w}**" for w in windows)}.
Os meses contam a partir do início da internação; os períodos *depois* começam no fim dela.

Em cada período, o paciente aparece pelo **prestador de maior custo** para ele (ou o **tipo** de
prestador, ou a **especialidade**: escolha em **Mostrar**). As faixas mostram como os pacientes passam de um
prestador para outro: se continuam com o mesmo ou mudam depois da internação.

- **sem item com valor**: nenhum item com valor do paciente no período.
- **demais prestadores**: o prestador de maior custo não está entre os mais comuns do período (aumente
  **Prestadores por período**).
- **Filtrar os pacientes**: cada caixa é um período. Ficam só os pacientes atendidos pelo prestador escolhido
  naquele período (mesmo que não seja o de maior custo). Caixa vazia = sem filtro. Com mais de uma escolha,
  o paciente precisa ter passado por **todas**.
- Só pacientes com câncer, internados, com a janela inteira nos dados.
- **Prestador** aparece como `id · tipo`: o id é o da base; o tipo e a especialidade de cada um estão na aba
  **Prestador × procedimento**.
""")
