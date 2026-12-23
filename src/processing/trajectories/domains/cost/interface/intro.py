"""Textos que explicam o app de custo (mostrados ao usuário, em português): aba Introdução, o guia no
topo da aba Custo por câncer e o guia da aba Paciente."""
import streamlit as st

from trajectories.core.formatting import thousands

from trajectories.domains.clinical.interface.intro import terms
from trajectories.config.rules import GROUPS

# O que é cada medida dos gráficos: o glossário, os guias e o tooltip de "Medida" usam isto.
MEASURE_HELP = {
    "Custo total": "Soma do **valor** de todos os itens com valor dos pacientes, no período (mês ou ano).",
    "Custo oncológico": "A parte do custo total que vem de **itens oncológicos**: biópsia, "
                        "anatomopatológico, quimioterapia, radioterapia, consulta com oncologista... "
                        "Não é o custo \"do câncer\": é só o custo desses itens.",
}


def _list(pattern):
    return ", ".join(f"`{t}`" for t in terms(pattern))


# Com a imputação (`cost impute`), medicamento e material ganham custo (preço público × quantidade da
# executante); sem ela, ficam sem valor como taxa e diária. Os textos abaixo mudam com isso.
IMPUTED_ITEM = ("| **Custo imputado** (medicamento e material) | a view traz esses itens **sem valor**: o custo é o "
                "**preço público** do código (CMED ou Banco de Preços em Saúde) × a **quantidade da executante**, "
                "corrigido pela inflação do mês. Entra no custo como qualquer item (aba **Medicamentos e "
                "materiais**) | 2 frascos de um antibiótico de R$ 30 (preço de jan/2015) em jan/2024: "
                "2 × R$ 30 × 1,655 = R$ 99,30 |\n")
NO_VALUE_ROW = {True: "| **Sem valor** | itens **sem valor** na view (-1) e sem custo imputado: não entram em nenhum "
                      "custo acima | uma diária, uma taxa, ou um medicamento sem preço público |",
                False: "| **Sem valor** | itens que a view traz **sem valor** (-1): não entram em nenhum custo acima "
                       "| uma diária ou um quimioterápico |"}
ONCO_WARNING = {
    True: """> ⚠️ **Os medicamentos (inclusive os quimioterápicos) têm custo imputado**, não o valor pago: preço
> público × quantidade da executante. Da CMED usamos o preço fábrica (PF), que é um **teto**. Os códigos
> sem preço público continuam sem valor, e as linhas da executante **sem solicitação** (~0,8%) ficam
> **fora** do custo, para não duplicar. Veja a aba **Medicamentos e materiais**.""",
    False: """> ⚠️ **O custo oncológico está subestimado.** Os medicamentos (inclusive os quimioterápicos) não têm
> valor nos dados: entram como oncológicos quando a descrição diz (ex.: `QT ORAL`), mas com custo vazio. Na prática, o custo oncológico é o de
> biópsias, anatomopatológicos, consultas com oncologista, sessões e honorários de radioterapia e
> quimioterapia.""",
}


IMPUTED_SOURCE = (" Medicamento e material, que vêm **sem valor**, ganham um **custo imputado**: o preço "
                  "público do código × a quantidade da executante (aba **Medicamentos e materiais**).")
CARE_NO_VALUE = {
    True: """- **Medicamento e material têm custo imputado, não o valor pago**: preço público (CMED, preço
  fábrica, que é um teto, ou Banco de Preços em Saúde) × quantidade da executante. Os códigos sem preço
  público, as taxas, as diárias e o gabarito continuam **sem valor** (contam em `n_sem_valor`), e as linhas
  da executante **sem solicitação** (~0,8%) ficam **fora** do custo. Por isso o custo de internação ainda
  está **subestimado**.""",
    False: """- **Material, medicamento, taxa, diária e gabarito não têm valor nos dados**: a view traz -1 em todos
  eles. Esses itens **não entram no custo** (contam em `n_sem_valor`). Por isso o custo de quimioterapia
  com medicamento e de internação está **subestimado**: o custo aqui é, na prática, o de consultas,
  serviços complementares (exames, procedimentos) e honorários.""",
}


def glossary(cfg, imputed=False):
    """O que é cada custo, com as regras deste processamento (do manifesto). imputed: medicamento e material
    têm custo imputado (`cost impute`)."""
    st.markdown(f"""
| Medida | O que é | Exemplo |
|---|---|---|
| **Custo** (de um item) | o **valor de tabela** do item (`vlr_unid_proced`, da view requisitante — a mesma dos eventos do app clínico) **corrigido pela inflação** do mês (IPCA). Cada linha é 1 item (a view não tem quantidade) | um hemograma de R$ 7,22 na tabela, feito em jan/2024: R$ 7,22 × 1,655 = R$ 11,95 |
{IMPUTED_ITEM if imputed else ""}| **Custo total** | {MEASURE_HELP["Custo total"]} | no mês: consulta R$ 100 + biópsia de pulmão R$ 150 = **R$ 250** |
| **Custo oncológico** | {MEASURE_HELP["Custo oncológico"]} | no mesmo mês: só a biópsia = **R$ 150** |
| **Demais** | custo total − custo oncológico: tudo que não é oncológico (consultas comuns, exames de rotina...) | R$ 250 − R$ 150 = **R$ 100** (a consulta) |
{NO_VALUE_ROW[imputed]}

**Quando um item é oncológico** (a mesma regra do app clínico):

- **o procedimento contém** {_list(cfg["padrao_oncologico"])};
- **ou a especialidade** do prestador contém {_list(cfg["especialidades_oncologicas"])};
- **e o procedimento não contém** {_list(cfg["excluir_oncologico"])} (antibiograma, endoscopia de rotina...).

{ONCO_WARNING[imputed]}
""")


def intro(man, imputed=False):
    cfg = man["config"]
    st.header("Custo dos pacientes com câncer — como ler este app")
    st.markdown(f"""
Este app reúne o que sabemos sobre o **custo dos pacientes com câncer de pulmão, próstata e
colorretal** nos dados da Unimed, entre **{cfg['data_inicio'][:4]} e {cfg['data_fim'][:4]}**. Ele tem três
partes, cada uma ligada a uma pergunta:

| Parte | O que responde | De onde vêm os dados |
|---|---|---|
| **PP1 · Custo por câncer e paciente** | Quanto custou cada câncer e cada paciente, mês a mês e ano a ano, antes e depois do diagnóstico | processamento de **custo**: os itens da view **requisitante**, com o valor de cada um |
| **PP2 · Impacto dos prestadores** | Quanto o custo muda de um prestador para outro (o **profissional** que pediu e a **instituição** que recebeu), na **internação** e no ano | processamento de **impacto**: o custo acima por prestador, mais a view **recebedor** (as instituições), e as internações de cada paciente |
| **Grupos de procedimentos** | Como os códigos de procedimento se agrupam pela descrição (embeddings), comparado com as categorias das regras dos rótulos | os códigos usados nos pacientes com câncer (`main.py cost embeddings`) |

**Quem são os pacientes.** O processamento de custo tem **{thousands(man.get('n_pacientes', 0))} pacientes**
e **{thousands(man.get('n_procedimentos', 0))} procedimentos** (toda a base). Os pacientes com câncer e os
grupos são identificados **como no app clínico**: DRG ou CID de câncer, e o sentinela (a data tratada
como diagnóstico) é o que vier primeiro entre o 1º CID e o 1º evento oncológico.

**De onde vem o custo.** De **todos os itens executados** (consultas, exames, honorários, materiais,
medicamentos, taxas, diárias...): a mesma view dos eventos do app clínico, só que com todos os itens e o
valor de cada um, corrigido pela inflação (seção 2).{IMPUTED_SOURCE if imputed else ""} As seções abaixo
explicam cada medida, como ela é contada e os cuidados ao ler. Cada aba também tem o seu guia no topo.
""")

    st.subheader("1. O que é cada custo")
    glossary(cfg, imputed)

    st.subheader("2. Como o custo é contado")
    st.markdown("""
- **Cada cobrança conta**: não colapsamos repetições nem refaturamentos (no app clínico, sim). Só a
  linha idêntica repetida na view é descartada.
- **Corrigido pela inflação**: o valor da view é de tabela, o mesmo de 2015 a 2025 (a tabela não foi
  corrigida, mas o pagamento sim). Todo custo do app é o valor de tabela × o **fator do mês** do
  atendimento: o IPCA geral do IBGE acumulado desde **jan/2015** (fator 1). Em média, 1,05 em 2015, 1,31
  em 2020 e 1,69 em 2024. O valor da view fica na coluna `custo_tabela` dos procedimentos.
""" + ("""- **Medicamento e material**: o custo imputado fica na coluna `custo_impu_med_mat` (na escala de
  jan/2015, como o `custo_tabela`) e o `custo` = (`custo_tabela` + `custo_impu_med_mat`) × o fator do mês.
  `qtd_executante` diz se a quantidade veio da executante (sim) ou se a linha contou 1 unidade (não).
""" if imputed else "") + """- **Por mês e por ano**: soma do custo dos procedimentos do paciente com data de atendimento naquele
  mês/ano. Mês sem procedimento = 0.
- **Na PP2**, o custo é o mesmo, agrupado **por prestador**: o profissional que pediu (view requisitante)
  ou a instituição que recebeu (view recebedor; nela o custo é valor × quantidade × o mesmo fator do mês,
  e o estorno entra com o sinal negativo). Só entram itens com valor e com prestador. A **internação** é montada a partir dos
  itens com local de atendimento *internação em hospital*; o recorte *na internação* usa só os itens com
  data dentro de uma internação do paciente.
""")

    st.subheader("3. Os grupos de pacientes")
    st.markdown("\n".join(f"- **`{g}`** — {t}" for g, t in GROUPS.items()))

    st.subheader("4. Cuidados ao interpretar")
    st.markdown(CARE_NO_VALUE[imputed] + """
- **Custo por câncer**: quem tem dois tipos de câncer entra nas duas linhas; na linha **"3 cânceres"**
  cada paciente conta uma vez só. Entra **todo o custo** do paciente, não só o do câncer, e em
  **qualquer data** (antes e depois do sentinela).
- **Datas** são as do atendimento, não as do faturamento.
- **Na PP2, as duas visões não somam o mesmo total.** O recebedor não traz o honorário pago direto ao
  médico cooperado: cobre só cerca de um quarto do custo do requisitante. Compare prestadores **dentro**
  da mesma visão, nunca uma visão com a outra.
- **O preço de cada código é fixo** (o mesmo em todo mês e todo prestador): quando um prestador custa
  mais, é porque fez **mais itens** (mais pacientes ou mais procedimentos por paciente), não porque cobra
  mais caro pelo mesmo item.
""")

    st.subheader("5. As abas")
    st.markdown("""
As abas de cada pergunta ficam dentro da sua seção: clique em **PP1** ou **PP2** e escolha a aba.

| Seção | Aba | Para quê |
|---|---|---|
| **PP1 · Custo por câncer e paciente** | **Custo por câncer** | Custo de todos os pacientes de cada câncer, mês a mês ou ano a ano, em todo o período |
| | **Paciente** | Escolha um paciente: custo por mês ou por ano (oncológico e demais, com o sentinela), séries e procedimentos |
| **PP2 · Impacto dos prestadores** | **Internações** | Quantos pacientes foram internados, quantos dias, e o custo nos 12 meses após a 1ª internação |
| | **Variabilidade entre prestadores** | O custo médio por paciente de cada procedimento comparado entre os prestadores (profissional ou instituição), no geral e separando internação e fora dela |
| | **Prestador × procedimento** | Os prestadores de um procedimento: preço (custo por item) × quantidade (itens por paciente) |
| | **Sankey de prestadores** | Por qual prestador os pacientes passam antes, durante e depois da 1ª internação |
| (fora das seções) | **Grupos de procedimentos** | Mapa dos códigos de procedimento pela descrição: os grupos que o modelo achou (KMeans ou BERTopic) ao lado das categorias das regras dos rótulos. Serve às duas perguntas (as categorias entram na PP1 e na PP2); precisa de `main.py cost embeddings` |
| | **Medicamentos e materiais** | Como o custo deles foi imputado (preço público × quantidade da executante): quantas linhas ganharam custo, por tipo e ano, o que ficou **fora**, os códigos cobrados em fração e o preço de cada código; precisa de `main.py cost prices` e `cost impute` |
| | **Limpeza dos dados** | O que foi descartado entre a view requisitante e os procedimentos finais |

Como usar e como ler cada gráfico: veja o guia no topo das abas **Custo por câncer** e **Paciente**.
Passe o mouse no **cabeçalho de qualquer tabela** para ver o que cada coluna significa.
""")


def cost_by_cancer_guide(cfg, imputed=False):
    """Explicação no topo da aba Custo por câncer."""
    with st.expander("Como usar e como ler o gráfico de custo por câncer", expanded=False):
        st.markdown("""
#### O que ele mostra
Quanto custaram, **somados**, todos os pacientes de cada câncer, **mês a mês** (ou ano a ano), em todo o
período dos dados. Cada linha é um câncer:

| Linha | Quem entra |
|---|---|
| **pulmao**, **prostata**, **colorretal** | pacientes com DRG ou CID daquele câncer (grupos `cancer_com_sentinela` e `cancer_sem_sentinela`) |
| **3 cânceres** | os pacientes dos 3 juntos, **cada um uma vez só** (quem tem pulmão e colorretal conta uma vez) |

Entra **todo o custo** desses pacientes (não só o do tratamento do câncer), **antes e depois** do
diagnóstico.

#### As medidas
""")
        glossary(cfg, imputed)
        st.markdown("""
#### Controles
| Controle | O que faz |
|---|---|
| **Agrupar por** | mês ou ano no eixo horizontal |
| **Medida** | custo total ou custo oncológico |
| **Câncer** | quais linhas aparecem (tire "3 cânceres" para comparar só os tipos) |

#### Como ler
- **Altura** do ponto = a medida escolhida naquele mês. Passe o mouse para ver também quantos pacientes
  e procedimentos houve.
- **Custo total** cresce com o **nº de pacientes**: um câncer mais comum custa mais no total. Compare
  com o nº de pacientes de cada câncer na tabela **No período inteiro**.
- Abaixo do gráfico: o **período inteiro** (uma linha por câncer, com o nº total de pacientes) e a
  **tabela mês a mês** do que está no gráfico.

#### Exemplo de uso
*"Quanto do custo dos pacientes de pulmão é oncológico?"*
1. Em **Câncer**, deixe só **pulmao**.
2. Em **Medida**, veja o **Custo total** e depois troque para **Custo oncológico**: a diferença entre os
   dois é o custo dos demais atendimentos (consultas comuns, exames de rotina, outras doenças).

#### Cuidados
""" + ("""- Medicamentos e materiais entram com o **custo imputado** (preço público, um teto, × quantidade da
  executante); taxas, diárias e os medicamentos sem preço público **não têm valor**, e as linhas da
  executante sem solicitação (~0,8%) ficam fora: o custo real é maior, principalmente o de internação.
""" if imputed else """- Medicamentos, materiais, taxas e diárias **não têm valor** nos dados: o custo real é maior,
  principalmente o oncológico (quimioterápicos) e o de internação.
""") + """- O custo é por **data de atendimento**: um mês com poucos dados (início ou fim da base) parece mais
  barato.
""")


def patient_guide(imputed=False):
    """Explicação no topo do gráfico do paciente."""
    no_value = ("medicamentos e materiais entram com o custo imputado; taxas e diárias vêm sem valor" if imputed
                else "medicamentos, materiais e diárias vêm sem valor")
    with st.expander("Como ler o custo do paciente", expanded=False):
        st.markdown(f"""
- Cada **barra** é o custo do paciente no dia, mês ou ano (escolha em *Agrupar por*): **vermelho = custo oncológico** (biópsia,
  anatomopatológico, consulta com oncologista, radioterapia...), **azul = demais** (todo o resto). A
  altura total da barra é o custo total.
- No **dia**, o gráfico mostra **um ano por vez** (escolha em *Ano*; começa no ano da sentinela).
- A linha **tracejada vermelha** é o **sentinela** (a data que tratamos como o diagnóstico).
- Passe o mouse numa barra para ver quantos procedimentos houve e quantos tinham **valor** (só
  esses entram no custo; {no_value}).
""" + ("""- O **segundo gráfico** mostra o mesmo custo separado em **medicamento** e **material** com custo
  imputado e o resto (cinza). Na aba **Procedimentos**, as colunas `custo_tabela` (o valor da view),
  `custo_impu_med_mat` (o imputado) e `qtd_executante` mostram de onde veio cada custo.
""" if imputed else "") + """- Nas abas abaixo: **Custo por dia**, **por mês** e **por ano** (só os períodos com procedimento;
  o mensal é a soma dos dias e o anual a soma dos meses),
  **Procedimentos** (cada item cobrado, com o seu custo) e **Resumo**.
""")
