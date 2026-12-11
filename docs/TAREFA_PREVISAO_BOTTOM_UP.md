# Tarefa de iniciação científica: GP_Custos_SERIH — previsão do custo de pacientes oncológicos com séries temporais

*Versão — novembro/2026*

## Pergunta de pesquisa (PP1)

*Dado o diagnóstico de câncer de pulmão, próstata e colorretal, qual é o custo total projetado
para o paciente no próximo ano e em horizontes mais longos (3 a 5 anos)?*

## Objetivo

Prever o **custo mensal de cada paciente** usando **só o custo e a data** (a série de custo por mês
do paciente), para **1, 3 e 5 anos** à frente. A previsão é **bottom-up**: o modelo prevê cada mês,
e a soma dos meses dá o custo total projetado do paciente (a resposta da PP1), o de cada câncer e o
total.

### Os dois cenários (o ponto central da tarefa)

**Todo modelo é treinado e avaliado duas vezes**, mudando só o histórico que ele vê de cada
paciente:

| cenário | o modelo é treinado com |
|---|---|
| **`plano`** | **todos os anos do paciente**: desde a entrada no plano (ou jan/2015, início da base) até a data de corte, inclusive os anos **antes** do câncer |
| **`sentinela`** | só os meses **a partir do diagnóstico** (a sentinela: o primeiro vestígio de câncer) até a data de corte; os anos antes do câncer são descartados |

Exemplo: um paciente que entrou no plano em 2016, foi diagnosticado em março de 2021, com data de
corte em 31/12/2023:

```
              2016         mar/2021         31/12/2023     2024
plano:         ├───────────────┼────────────────┤ ───prevê──▶
sentinela:                     ├────────────────┤ ───prevê──▶
               ◀── anos antes ─▶◀── após o diagnóstico ─▶
```

Nos dois cenários, a data de corte e o período previsto são **os mesmos**; muda o histórico que o
modelo vê (e, por isso, alguns pacientes com pouco tempo desde o diagnóstico só entram no `plano`;
ver a coorte). A pergunta é: **os anos antes do câncer ajudam a prever o custo, ou
basta (ou é melhor) olhar só depois do diagnóstico?**

**Por que séries temporais:** a tarefa anterior previu o custo total do paciente sem olhar o tempo,
e não deu bons resultados. Agora olhamos o custo de cada paciente mês a mês.

---

## Dados

Na sumatra, em `/data/predicao-custo/custos/`.

> **Atenção: os dados vão de janeiro/2015 a junho/2025. Eles acabam no MEIO de 2025.**
> Em 2025 só existem 6 meses (jan a jun). Por isso:
> - **2025 nunca entra no treino** nem na escolha dos hiperparâmetros;
> - os testes de 1, 3 e 5 anos terminam em **dezembro/2024**, o último ano completo;
> - os 6 meses de 2025 servem só para o **teste extra** (treino até 31/12/2024, previsão de jan a
>   jun/2025).
>
> Cuidado ao somar 2025: o "custo anual" de 2025 é só meio ano e parece muito menor do que os outros.

**Primeiro entendam este documento inteiro** (o desenho e os passos). O
[TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md) vem **depois**: ele é o manual de como fazer cada passo
(consultar os dados, montar as séries, treinar os modelos), e cada passo abaixo diz qual seção dele
usar.

- **Série a prever:** `series/mensal/`, coluna `custo` (o custo total do mês). Não usem
  `custo_oncologico`.
- **Muitos meses valem 0** (meses sem procedimento). A série é intermitente e com poucos meses muito
  caros.
- **Só ~41% das cobranças têm valor** (material, medicamento, taxa e diária vêm sem valor). Não
  imputem: documentem a limitação.
- **Nada além do custo e da data entra no modelo.** `pacientes.parquet` serve só para montar a coorte, o
  câncer e o início das séries.

---

## Desenho

### O que é a data de corte

A **data de corte** é o "hoje" da simulação: o último dia de um ano completo (31 de dezembro). Ela
separa o passado, que o modelo vê, do futuro, que ele tem que prever:

```
2015 ─────────────────────── 31/12/2023 │ 2024 ─────────────────
   passado: o modelo treina com isto    │ futuro: o modelo prevê isto
```

Como o "futuro" (2024) já aconteceu e está na base, comparamos o previsto com o real e medimos o
erro. **Nada depois da data de corte pode entrar no treino.**

### Exemplo: as linhas de um paciente

A série de cada paciente é uma tabela com **uma linha por mês**. Exemplo **ilustrativo** (não é um
paciente real), no teste extra: o modelo treina com os meses até 31/12/2024 e prevê jan a
jun/2025, que depois são comparados com o real:

| id_pessoa | mes | custo real (R$) | uso | previsto (R$) |
|---|---|---|---|---|
| 123456 | 2024-01-01 | 0,00 | treino | |
| 123456 | 2024-02-01 | 85,40 | treino | |
| 123456 | 2024-03-01 | 1.240,00 | treino | |
| 123456 | 2024-04-01 | 3.180,50 | treino | |
| 123456 | 2024-05-01 | 2.950,00 | treino | |
| 123456 | 2024-06-01 | 3.020,10 | treino | |
| 123456 | 2024-07-01 | 410,00 | treino | |
| 123456 | 2024-08-01 | 0,00 | treino | |
| 123456 | 2024-09-01 | 620,30 | treino | |
| 123456 | 2024-10-01 | 0,00 | treino | |
| 123456 | 2024-11-01 | 380,00 | treino | |
| 123456 | 2024-12-01 | 0,00 | treino | |
| 123456 | 2025-01-01 | 250,00 | teste | 520,00 |
| 123456 | 2025-02-01 | 0,00 | teste | 480,00 |
| 123456 | 2025-03-01 | 1.100,00 | teste | 470,00 |
| 123456 | 2025-04-01 | 0,00 | teste | 460,00 |
| 123456 | 2025-05-01 | 300,00 | teste | 450,00 |
| 123456 | 2025-06-01 | 0,00 | teste | 440,00 |

- `mes` é sempre o 1º dia do mês. Os meses sem procedimento valem **0** e precisam estar na
  tabela.
- A tabela mostra só 2024 para caber. No cenário `plano`, a série vem desde a entrada no plano; no
  `sentinela`, desde o diagnóstico (neste exemplo, mar/2022, antes das linhas mostradas).
- Somando o teste: o real foi **R$ 1.650,00** e o previsto **R$ 2.820,00** (erro do montante de
  +71%). O que importa para a PP1 é essa **soma** de cada paciente; acertar cada mês é difícil
  (o modelo espalha o custo em vez de prever os meses com e sem gasto).

### Quem entra: a coorte

**Coorte** é o grupo de pacientes que entra na previsão. Na data de corte, um paciente entra se:

1. tem um dos 3 cânceres (pulmão, próstata ou colorretal);
2. já tinha diagnóstico (a sentinela é anterior ou igual à data de corte);
3. **continua no plano até o fim dos dados (junho/2025)**;
4. **tem pelo menos 24 meses de série na data de corte, no cenário**:
   - no **`sentinela`**, 24 meses desde o diagnóstico (ex.: corte 31/12/2023 → diagnóstico até
     31/12/2021);
   - no **`plano`**, 24 meses desde a entrada no plano. Só fica de fora quem tem menos de 24 meses
     de série no total, mesmo que tenha sido diagnosticado há pouco.

> **Só entram pacientes que continuam no plano até junho/2025.** Queremos prever o custo de quem
> **continua gerando custo para a Unimed**, até 5 anos à frente. Quem saiu do plano (mudou de plano,
> cancelou ou faleceu) passa a ter custo zero de repente, e isso atrapalha toda a previsão: o modelo
> aprenderia quedas para zero que não têm a ver com o tratamento. Por isso esses pacientes ficam
> **fora do treino e do teste**, em todas as datas de corte.

- A regra usa a **data de saída do plano** (`data_exclusao` em `pacientes.parquet`): entra quem não
  tem data de saída ou saiu depois de 30/06/2025. **Não usem "teve procedimento em 2025"** como
  regra: um paciente pode continuar no plano e não ter procedimento em jan a jun/2025, e escolher
  pacientes pelo próprio custo do período de teste deixaria o resultado melhor do que é.
- Por isso, **os resultados valem para pacientes que continuam no plano**. Isso deve estar escrito
  no documento de resultados.

> **Só entram séries com pelo menos 24 meses.** Pacientes com poucos meses (diagnóstico recente no
> `sentinela`, ou pouco tempo de plano no `plano`) dão séries curtas demais: vários modelos não
> conseguem prever com elas. Em vez de mudar a previsão desses pacientes, eles **ficam de fora**:
> - no **`sentinela`**, a série começa no diagnóstico: fica de fora quem foi diagnosticado há
>   menos de 24 meses;
> - no **`plano`**, a série começa na entrada no plano: fica de fora só quem tem menos de 24 meses
>   de plano até o corte;
> - vale para o treino e para a coorte (onde o erro é medido).
>
> Por isso a coorte do `plano` pode ter **mais pacientes** que a do `sentinela` (os diagnosticados
> há pouco, mas com tempo de plano). Os dois cenários são comparados de **duas formas** (seção
> "Métricas"): cada um com a sua coorte inteira, e só nos pacientes que estão nas duas coortes.
> Escrevam no documento de resultados para quem cada resultado vale.

Exemplo, com data de corte em 31/12/2023:

| paciente | diagnóstico | saída do plano | entra? |
|---|---|---|---|
| A | mar/2021 | — (continua no plano) | **sim** nos dois cenários (33 meses desde o diagnóstico) |
| E | mar/2022 | — (no plano desde 2016) | **sim no `plano`** (96 meses de plano); **não no `sentinela`** (só 22 meses desde o diagnóstico) |
| B | mai/2024 | — | não: o diagnóstico é depois do corte |
| C | jan/2020 | ago/2023 | não: saiu do plano |
| D | out/2021 | fev/2024 | não: saiu do plano antes de jun/2025 |

- **Cada data de corte tem a sua coorte**: no corte de 2019, o `sentinela` só tem os diagnosticados
  até 2017; o `plano`, os diagnosticados até 2019 com 24 meses de plano ou mais.
- **Duas comparações entre os cenários:** cada um com a sua coorte inteira, e só nos pacientes das
  duas coortes (seção "Métricas").
- **Treino × coorte:** no **treino** do `plano` entram também os pacientes com câncer que ainda não
  tinham diagnóstico na data de corte, com todo o histórico deles, se ele tiver 24 meses ou mais; no
  `sentinela`, eles ainda não entram, porque o treino só começa no diagnóstico. O erro é medido só
  na coorte de cada cenário.
- Quem tem 2 cânceres entra nos dois.
- Anotem, por câncer, quantos pacientes ficaram de fora por terem saído do plano e quantos por
  terem menos de 24 meses de série em cada cenário: isso vai para o documento de resultados.

### Quais datas

- **Datas (iguais para todos):** cada horizonte tem a sua data de corte, para que os anos a prever
  existam na base.
- **As mesmas datas valem para os dois cenários** (`plano` e `sentinela`). O que muda entre eles é
  quantos meses de histórico cada paciente tem em cada data de corte e, por isso, quem tem os 24
  meses para entrar na coorte (exemplos na seção "Divisão em treino, validação e teste").

| horizonte | teste: data de corte → prevê | validação: para escolher os hiperparâmetros |
|---|---|---|
| **1 ano** | 31/12/2023 → 2024 | cortes em 2020, 2021 e 2022, prevendo o ano seguinte |
| **3 anos** | 31/12/2021 → 2022 a 2024 | corte em 2018, prevendo 2019 a 2021 |
| **5 anos** | 31/12/2019 → 2020 a 2024 | não cabe na base: usem os hiperparâmetros dos 3 anos |
| **teste extra (6 meses)** | 31/12/2024 → jan a jun/2025 | usem os hiperparâmetros do 1 ano |

- O **teste** é feito uma vez só, no fim. A **validação** usa datas de corte mais antigas, para
  escolher os hiperparâmetros sem olhar o teste.
- **Paciente sem as datas cheias para a validação do seu horizonte** (por exemplo, no horizonte de
  3 anos, quem ainda não estava na coorte do corte de 2018): usa os **mesmos hiperparâmetros da
  validação de 1 ano**.

- **2025 só no teste:** os dados acabam no meio de 2025: só existem jan a jun/2025. Esses 6 meses
  servem apenas para o **teste extra**: o modelo treina com tudo até 31/12/2024 e prevê o
  1º semestre de 2025, o período mais recente da base. 2025 nunca entra no treino nem na escolha dos
  hiperparâmetros.
- Tudo com `SEED = 42`.

### Divisão em treino, validação e teste

#### O que é cada parte

Em séries temporais, a divisão é sempre **pelo tempo**: o passado ensina, o futuro confere. Nunca se
sorteiam meses (como no 80/20 aleatório e no K-fold da tarefa anterior), porque aí o modelo
aprenderia com meses que vêm **depois** dos que ele tem que prever.

| parte | o que é | para que serve | quando é usada |
|---|---|---|---|
| **Treino** | os meses **antes** da data de corte | o modelo aprende com eles | em toda rodada, para treinar |
| **Validação** | meses que o modelo **não viu**, mas que **não são** os do teste | comparar as opções de cada modelo (os hiperparâmetros) e escolher a melhor | **várias vezes**: uma para cada opção testada |
| **Teste** | os meses **finais**, guardados até o fim | medir o erro do modelo já escolhido: é o número que vai para o documento de resultados | **uma vez só**, no fim, com a opção já escolhida |

Se o teste for usado para trocar a opção (olhar o erro, não gostar e testar outra), ele passa a
fazer o papel da validação, e o erro final fica menor do que o modelo realmente erra.

**Hiperparâmetro** é uma opção do modelo que não é aprendida sozinha. Exemplo: nas árvores, quantos
meses anteriores o modelo olha para prever o próximo (`window_length` = 3, 6 ou 12). Para saber qual
é melhor, roda-se cada opção na **validação** e fica-se com a de menor erro. O **teste** só é usado
depois, com a opção já escolhida.

#### Exemplo no cenário `plano` (horizonte de 1 ano)

Um paciente que entrou no plano em jan/2016 e foi diagnosticado em mar/2018 (valores
**ilustrativos**). No `plano`, o treino usa **todos os meses do paciente**, desde a entrada no
plano. Cada coluna é uma rodada: a validação tem 3 rodadas, cada uma com uma data de corte, e o
teste tem 1.

| ano | custo real no ano | validação 1 (corte 31/12/2020) | validação 2 (corte 31/12/2021) | validação 3 (corte 31/12/2022) | **teste** (corte 31/12/2023) |
|---|---|---|---|---|---|
| 2016 a 2017 (antes do diagnóstico) | R$ 900 por ano | treino | treino | treino | treino |
| 2018 (diagnóstico em março) | R$ 8.700 | treino | treino | treino | treino |
| 2019 | R$ 7.400 | treino | treino | treino | treino |
| 2020 | R$ 6.200 | treino | treino | treino | treino |
| 2021 | R$ 4.800 | **prevê** | treino | treino | treino |
| 2022 | R$ 3.500 | — | **prevê** | treino | treino |
| 2023 | R$ 3.100 | — | — | **prevê** | treino |
| 2024 | R$ 2.400 | — | — | — | **prevê** |
| **meses de treino** | | 60 | 72 | 84 | 96 |

- Em cada rodada, o modelo treina com os meses marcados "treino" e prevê, **mês a mês**, os 12
  meses do ano marcado "prevê". Os anos marcados "—" ficam escondidos naquela rodada.
- Na validação 1, o modelo vê de jan/2016 a dez/2020 e prevê 2021. A soma dos 12 meses previstos é
  comparada com os R$ 4.800 reais. O mesmo nas validações 2 e 3.
- O erro das 3 validações é tirado em **média**. É essa média que decide qual opção do modelo é a
  melhor.
- Só então vem o **teste**: com a opção escolhida, o modelo treina com tudo até 31/12/2023 e prevê
  2024. O erro em 2024 é o resultado final.
- Isso vale para **todos os pacientes da coorte ao mesmo tempo**: o erro de cada rodada junta o de
  todos eles.

Dentro de uma rodada, as linhas são os meses do paciente. No teste, por exemplo:

| mes | custo real (R$) | parte |
|---|---|---|
| 2016-01-01 | 0,00 | treino |
| ... | ... | treino |
| 2023-11-01 | 640,00 | treino |
| 2023-12-01 | 0,00 | treino |
| 2024-01-01 | 210,00 | teste (prevê) |
| 2024-02-01 | 0,00 | teste (prevê) |
| ... | ... | ... |
| 2024-12-01 | 380,00 | teste (prevê) |

#### Exemplo no cenário `sentinela` (o mesmo paciente)

No `sentinela`, as rodadas, as datas de corte e os anos previstos são iguais aos do `plano`. **O
que muda é o treino: ele só começa no mês da sentinela** (mar/2018). Os meses antes do diagnóstico
ficam de fora.

| ano | custo real no ano | validação 1 (corte 31/12/2020) | validação 2 (corte 31/12/2021) | validação 3 (corte 31/12/2022) | **teste** (corte 31/12/2023) |
|---|---|---|---|---|---|
| 2016 a 2017 (antes do diagnóstico) | R$ 900 por ano | — (fora: antes da sentinela) | — | — | — |
| 2018 (diagnóstico em março) | R$ 8.700 | treino, **a partir de março** | treino, a partir de março | treino, a partir de março | treino, a partir de março |
| 2019 | R$ 7.400 | treino | treino | treino | treino |
| 2020 | R$ 6.200 | treino | treino | treino | treino |
| 2021 | R$ 4.800 | **prevê** | treino | treino | treino |
| 2022 | R$ 3.500 | — | **prevê** | treino | treino |
| 2023 | R$ 3.100 | — | — | **prevê** | treino |
| 2024 | R$ 2.400 | — | — | — | **prevê** |
| **meses de treino** | | 34 | 46 | 58 | 70 |

Nos meses em volta do diagnóstico, a diferença entre os dois cenários fica assim:

| mes | custo real (R$) | `plano` | `sentinela` |
|---|---|---|---|
| 2017-12-01 | 0,00 | treino | — (antes da sentinela) |
| 2018-01-01 | 0,00 | treino | — (antes da sentinela) |
| 2018-02-01 | 120,00 | treino | — (antes da sentinela) |
| 2018-03-01 | 1.240,00 | treino | **treino: 1º mês da série** (a sentinela) |
| 2018-04-01 | 2.100,00 | treino | treino |
| ... | ... | treino | treino |

- **O que é igual:** os anos previstos em cada rodada. Este paciente está nas duas coortes, então
  entra na comparação entre os cenários.
- **O que muda:** só o histórico do treino. O `plano` vê 60 a 96 meses deste paciente; o
  `sentinela`, 34 a 70.
- **Sem séries curtas:** no `sentinela`, quem tem menos de 24 meses desde o diagnóstico fica de fora
  (seção "Quem entra: a coorte"). Este paciente, diagnosticado em mar/2018, já tem 34 meses na
  validação 1.
- **5 anos (corte 31/12/2019):** no `sentinela`, o histórico vai do diagnóstico até 2019, ou seja, no
  máximo 5 anos (a base começa em 2015).
- **"Meses desde o início da série"**, que os modelos de árvore usam, no `sentinela` é o tempo desde
  o diagnóstico.

#### E quem foi diagnosticado há menos de 24 meses (ou depois do corte)?

Um paciente que entrou no plano em jan/2016 e só foi diagnosticado em **mar/2022**:

| rodada | data de corte | entra no erro? | treino no `plano` | treino no `sentinela` |
|---|---|---|---|---|
| validação 1 | 31/12/2020 | não: ainda sem diagnóstico | jan/2016 a dez/2020 (60 meses) | — (o treino só começa no diagnóstico) |
| validação 2 | 31/12/2021 | não: ainda sem diagnóstico | jan/2016 a dez/2021 (72 meses) | — (o treino só começa no diagnóstico) |
| validação 3 | 31/12/2022 | no `plano` sim; no `sentinela` não (10 meses) | jan/2016 a dez/2022 (84 meses) | — (10 meses: menos de 24) |
| **teste** | 31/12/2023 | no `plano` sim; no `sentinela` não (22 meses) | jan/2016 a dez/2023 (96 meses) | — (22 meses: menos de 24) |
| teste extra | 31/12/2024 | sim nos dois (34 meses) | jan/2016 a dez/2024 (108 meses) | mar/2022 a dez/2024 (34 meses) |

- No `plano`, ele **já ajuda a treinar** nas validações 1 e 2, mesmo sem diagnóstico, porque esse
  cenário usa todos os dados do paciente.
- No `plano`, ele **entra no erro** a partir da validação 3 (já diagnosticado, com mais de 24 meses
  de plano).
- No `sentinela`, ele só entra no treino e no erro quando já tem 24 meses desde o diagnóstico (no
  teste extra).
- Na comparação de cada cenário com a sua coorte inteira, ele conta no `plano` a partir da
  validação 3. Na comparação só com os pacientes das duas coortes, ele só conta no teste extra.

#### Os outros horizontes

A ideia é a mesma, só muda o tamanho do pedaço previsto:

```
1 ano    validação: corte 31/12/2020 → prevê 2021  (e cortes 2021 → 2022, 2022 → 2023)
         teste:     corte 31/12/2023 → prevê 2024
3 anos   validação: corte 31/12/2018 → prevê 2019 a 2021
         teste:     corte 31/12/2021 → prevê 2022 a 2024
5 anos   teste:     corte 31/12/2019 → prevê 2020 a 2024   (usa a escolha feita nos 3 anos)
extra    teste:     corte 31/12/2024 → prevê jan a jun/2025 (usa a escolha feita no 1 ano)
```

Paciente sem as datas cheias para a validação do seu horizonte: usa os mesmos hiperparâmetros da
validação de 1 ano.

#### A sequência, sempre igual

1. Para cada opção de hiperparâmetros, rodar todas as rodadas de **validação** e calcular o erro
   médio.
2. Escolher a opção com o **menor erro médio**.
3. Com ela, **treinar de novo com tudo até a data de corte do teste**.
4. Prever o **teste uma única vez** e calcular as métricas finais. Depois de ver o teste, não se
   volta para trocar a opção.

Essa sequência é feita **duas vezes, uma para cada cenário**: a escolha dos hiperparâmetros do
`plano` e a do `sentinela` são separadas, porque o melhor para um histórico longo pode não ser o
melhor para um curto.

---

## Modelos (sugestão de divisão)

Cada aluno testa **um modelo de cada família**: um de **séries temporais**, um **fundacional** e um
de **árvore**. Cada modelo roda **nos dois cenários**, nos **três horizontes** e no teste extra.

| Aluno(a) | Séries temporais | Fundacional | Árvore |
|---|---|---|---|
| Gabi | **Prophet** (um por paciente) | **TimesFM** (Google) | **LightGBM** |
| Gabriel | **AutoARIMA** (sktime) | **TabPFN** | **XGBoost** |
| Leandro | **AutoETS** (sktime) | **Timestral** (Mistral) | **CatBoost** |
| **Todos** | **Baselines:** média dos últimos 12 meses e último ano repetido | | |

- **Séries temporais:** um modelo por paciente, ajustado só na série dele.
- **Fundacionais:** modelos pré-treinados em milhões de séries, que preveem sem treino na nossa base.
  Timestral e TimesFM recebem a série de cada paciente e devolvem os meses seguintes; o TabPFN entra no
  lugar da árvore, como abaixo. Nada de APIs externas (como o TimeGPT). O Timestral também aceita
  variáveis do passado (as contagens de procedimentos): por isso ele é usado de novo na continuação,
  a tarefa 2.
- **GPU:** se algum modelo precisar de GPU (os fundacionais e o TabPFN ficam muito mais rápidos com
  ela), **avisem antes de rodar**: criamos uma máquina no RunPod.
- **Árvores:** pelo próprio sktime (`make_reduction`): **um único modelo para todos os pacientes**,
  que usa os últimos meses de custo para prever o mês seguinte. Os hiperparâmetros estão na grade
  abaixo.
- O código de cada família está no tutorial, seção 5.
- **Nenhum modelo vale a pena se não vencer as baselines.**

### Hiperparâmetros: Grid Search, com a mesma grade para todos

Para os resultados serem comparáveis entre os alunos, **todos usam Grid Search** (testar todas as
combinações da grade) com **esta grade**, sem mudar os valores:

| modelo | grade | combinações |
|---|---|---|
| **LightGBM**, **XGBoost**, **CatBoost** | `window_length`: 3, 6, 12 · nº de árvores: 200, 500 · taxa de aprendizado: 0,05, 0,1 · profundidade máxima: 3, 6 (perda Tweedie com potência 1,5, fixa) | 24 |
| **Prophet** | `growth`: `"flat"`, `"linear"` · `changepoint_prior_scale`: 0,01, 0,1, 0,5 · `yearly_seasonality`: sim, não | 12 |
| **AutoARIMA**, **AutoETS** | sem grade: o próprio modelo escolhe a melhor configuração para cada paciente | 1 |
| **TimesFM** | sem grade: um único modelo (`google/timesfm-2.5-200m-pytorch`, a versão 2.5) | 1 |
| **Timestral** | tamanho do modelo: `Timestral-28M`, `Timestral-209M` | 2 |
| **TabPFN** | meses anteriores (`LAGS`): 3, 6, 12 | 3 |
| **Baselines** | sem grade | 1 |

- Os nomes dos parâmetros em cada biblioteca: nº de árvores = `n_estimators` (`iterations` no
  CatBoost); taxa de aprendizado = `learning_rate`; profundidade máxima = `max_depth` (`depth` no
  CatBoost).
- Tudo com `SEED = 42`.

---

## Passo a passo

**Sigam estes passos na ordem.** Cada passo diz o que fazer, como fazer, o que salvar e quando ele
está pronto. Leiam os passos todos antes de começar; depois, ao executar cada um, abram a seção do
[TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md) indicada nele, onde está o código para consultar os
dados e treinar os modelos.

**Bibliotecas:** o ambiente da tarefa anterior já tem o principal (pandas, scikit-learn, XGBoost,
LightGBM, CatBoost, Optuna, SHAP). Para as séries temporais e os fundacionais, pode ser necessário
acrescentar no projeto de vocês:

```bash
poetry add sktime statsforecast prophet tabpfn pyarrow plotly
# TimesFM 2.5 (não a 3.0: os pesos da 3.0 não podem ter uso comercial fora do Google Cloud);
# do código-fonte, como no tutorial (seção 5.4)
poetry add git+https://github.com/mistralai/timestral.git      # Timestral: Python >= 3.10, torch >= 2.4
```

**GPU:** se algum modelo precisar de GPU, **avisem antes de rodar**: criamos uma máquina no RunPod.

### Passo 1 — Ler a base

- A base está em **`/data/predicao-custo/custos/`** (só na sumatra). Ela é o resultado do
  processamento de custo e **não deve ser alterada**.
- **Ela vai de jan/2015 a jun/2025: os dados acabam no meio de 2025.** Como 2025 está incompleto,
  **2025 é usado só no teste extra** (passo 6), nunca no treino.
- O que vocês vão usar:

| arquivo | para quê |
|---|---|
| `series/mensal/` | **o custo de cada paciente em cada mês** (a série a prever) |
| `pacientes.parquet` | quem tem cada câncer, a data do diagnóstico (`sentinela_data`), entrada e saída do plano |
| `series/por_cancer_mensal.parquet` | **só para a análise descritiva** (figura 7 do passo 2): o custo somado de **todos** os pacientes de cada câncer, mês a mês, o mesmo da aba "Custo por câncer" da interface. Não entra nos modelos nem serve de "real" das previsões, porque soma todos os pacientes, e não só os da coorte |

- Leiam as seções 1 a 3 do tutorial e rodem as receitas de leitura. Sempre usem `columns=` e
  `filters=` para ler só o necessário (a base é grande).

**Pronto quando:** conseguem ler `pacientes.parquet` e a série mensal de um paciente.

### Passo 2 — Análise descritiva dos dados

Antes de qualquer modelo, conheçam as séries. Façam e guardem as figuras de:

1. % de meses com custo por paciente (quantos meses são zero);
2. distribuição do custo mensal e do custo anual por paciente (histograma, em escala log);
3. sazonalidade: custo médio por mês do ano;
4. **custo médio por mês antes e depois do diagnóstico** (de −24 a +60 meses da sentinela), por
   câncer;
5. tamanho das séries (meses de histórico) nos cenários `plano` e `sentinela`, marcando o mínimo de
   24 meses;
6. quantos pacientes com câncer ficam fora da coorte, por câncer: os que saíram do plano antes de
   jun/2025 e os que têm menos de 24 meses de série em cada cenário;
7. custo total por mês de 2015 a 2024, por câncer, marcando 2020–2021 (COVID). Usem
   `series/por_cancer_mensal.parquet`, que já vem somado por câncer e por mês.

**Pronto quando:** as 7 figuras estão salvas, cada uma com 1 ou 2 frases do que mostram (vão para o
documento de resultados).

### Passo 3 — Montar as séries de cada data de corte e cenário

Com o código das seções 4.2 a 4.4 do tutorial. Para **cada data de corte** (as de teste e as de
validação) e **cada cenário**:

1. `cohort = cohort_at(corte)`: os pacientes já diagnosticados e no plano na data de corte;
2. `STARTS[cenário]`: o mês em que a série de cada paciente começa;
3. `monthly_panel(...)`: a série mensal de cada paciente, com os meses sem procedimento = 0;
4. separar **treino** (meses até a data de corte, só das séries com 24 meses ou mais) e **teste**
   (meses do horizonte), como na seção "Divisão em treino, validação e teste";
5. `cohorts["plano"]`, `cohorts["sentinela"]` e `common`: a coorte de cada cenário e os pacientes
   que estão nas duas (seção "Quem entra: a coorte").

Anotem, para cada corte: nº de pacientes por câncer **na coorte de cada cenário e nas duas**, e a
mediana de meses de histórico em cada cenário (vão para o documento de resultados).

**Pronto quando:** para o corte 31/12/2023 vocês têm `train["plano"]`, `train["sentinela"]`, `test`
e as coortes. A coorte do `plano` tem **o mesmo número ou mais** pacientes que a do `sentinela`
(os que têm menos de 24 meses desde o diagnóstico, mas 24 ou mais de plano), e `common` é igual à
coorte do `sentinela`.

### Passo 4 — Baselines

Com o código da seção 5.1 do tutorial, rodem as **2 baselines** em todos os cortes, nos dois
cenários:

- **média dos últimos 12 meses** do paciente, repetida no horizonte;
- **último ano repetido**: os 12 últimos meses do paciente, repetidos ano a ano.

**Salvar:** as previsões no formato padrão (tutorial, seção 4.6) e as métricas delas (passo 7) em
`metricas_baselines.csv`.

**Pronto quando:** existe a tabela de métricas das baselines. Todo modelo é comparado com ela.

### Passo 5 — Escolher os hiperparâmetros na validação

Para **cada um dos seus 3 modelos**, em cada cenário, com o código da seção 5 do tutorial:

1. usem **Grid Search** com a grade da seção "Hiperparâmetros: Grid Search, com a mesma grade para
   todos" (`SEED = 42`), sem mudar os valores;
2. para cada combinação, treinem em cada **corte de validação** e meçam o erro no horizonte seguinte
   (tutorial, seção 5.5);
3. tirem a **média** dos cortes de validação;
4. escolham a combinação com o **menor MAE do custo total do paciente no horizonte**; o erro do
   montante desempata.

Regras: perda Tweedie nas árvores, média prevista nos fundacionais, sem log no alvo.

**Salvar:** `hiperparametros_<modelo>.csv` com **todas** as combinações testadas (uma linha por
combinação × cenário × horizonte, com as métricas de validação).

**Pronto quando:** cada modelo tem a combinação escolhida para cada cenário e horizonte.

### Passo 6 — Treino final e previsão do teste

Com a combinação escolhida no passo 5 (paciente sem as datas cheias para a validação do seu
horizonte: os mesmos hiperparâmetros da validação de 1 ano):

1. treinem **de novo com tudo até a data de corte do teste** (31/12/2023, 31/12/2021 ou
   31/12/2019);
2. prevejam o horizonte **uma única vez**;
3. salvem no formato padrão, como `previsoes_<modelo>_<cenario>_<horizonte>.parquet`
   (ex.: `previsoes_prophet_sentinela_12m.parquet`).

**Não voltem ao passo 5 depois de ver o teste.** Se voltarem, o resultado fica otimista e não vale.

4. **Teste extra (6 meses):** com os hiperparâmetros escolhidos para o horizonte de 1 ano, treinem
   com tudo até **31/12/2024** e prevejam **jan a jun/2025** (`MONTHS = 6`). Salvem como
   `previsoes_<modelo>_<cenario>_6m.parquet`.

**Pronto quando:** existem as previsões de teste de cada modelo, cenário e horizonte (3 modelos × 2
cenários × 4 testes: 1, 3 e 5 anos e o extra de 6 meses = 24 arquivos por aluno).

### Passo 7 — Calcular as métricas

Com o código das seções 4.7 e 4.8 do tutorial, para cada arquivo de previsão:

1. somem os meses: custo de cada paciente **em cada ano** e **no horizonte inteiro** (a resposta
   da PP1);
2. calculem as métricas da seção "Métricas", **no total e por câncer**;
3. calculem também por **tempo desde o diagnóstico** (24–35, 36–59 e 60 meses ou mais) e por
   **ano do horizonte** (1 a 5);
4. comparem os cenários das **duas formas** da seção "Métricas": cada um com a sua coorte inteira,
   e só os pacientes que estão nas duas coortes.

**Salvar:** `metricas_<modelo>.csv`, uma linha por modelo × cenário × horizonte × recorte, com as
colunas `modelo, cenario, horizonte, recorte, MAE, RMSE, R2, WAPE, erro_montante_%`.

**Pronto quando:** dá para comparar, na mesma tabela, os seus modelos, as baselines e os dois
cenários.

### Passo 8 — Gráficos

Façam estes 5 gráficos, para os seus modelos e as baselines:

1. **Custo por câncer ao longo do tempo:** histórico, real e previsto (como a aba **Custo por
   câncer** da interface). O código está pronto na seção 4.9 do tutorial.
2. **Resposta da PP1:** custo projetado × real por paciente em 1, 3 e 5 anos, por câncer.
3. **Erro por ano do horizonte** (ano 1 a 5).
4. **`plano` × `sentinela`**, nas duas comparações (cada um com a sua coorte inteira e só os
   pacientes das duas coortes), inclusive pelo tempo desde o diagnóstico.
5. **3 a 5 pacientes de exemplo:** custo mensal real e previsto nos dois cenários.

**Pronto quando:** os 5 gráficos estão salvos, com título, eixos em R$ e legenda.

### Passo 9 — Interpretar os resultados

1. **Árvores:** importância das variáveis e SHAP (`shap.TreeExplainer`).
2. **Prophet:** os componentes de tendência e sazonalidade (`plot_components`) de alguns pacientes.
3. **Todos:** onde cada modelo erra mais (pacientes de alto custo, diagnóstico recente, um câncer
   específico).
4. Respondam por escrito: **qual cenário (`plano` ou `sentinela`) foi melhor, e para quem?** **Até
   quantos anos o custo é previsível com erro aceitável?**

**Pronto quando:** as respostas estão escritas, cada uma apoiada numa tabela ou num gráfico.

### Passo 10 — Documento com os resultados

Escrevam o documento com os resultados, como na seção "O que entregar": as tabelas de métricas, os
gráficos e as respostas do passo 9.

---

## Métricas

Sempre em R$, por modelo, cenário e horizonte (inclusive o teste extra), **no total e por câncer**:

| nível | métricas |
|---|---|
| **paciente: custo total no horizonte** (a resposta da PP1; no teste extra, jan a jun/2025) | MAE, RMSE, R², WAPE |
| paciente × ano do horizonte (ano 1 a 5) | MAE, WAPE |
| montante (soma por câncer e total) | erro do montante (%) |

- **WAPE** = Σ|erro| / Σ real. **Erro do montante** = (Σ previsto − Σ real) / Σ real.
- Também pelo **tempo desde o diagnóstico** (24–35, 36–59 e 60 meses ou mais): é onde os dois
  cenários mais se diferenciam.

**Duas comparações entre os cenários** (as duas vão para o documento de resultados):

1. **Cada cenário com a sua coorte inteira:** o resultado real de cada um, com quantidades
   diferentes de pacientes. Mostra quanto cada cenário erra para todos os pacientes que ele
   consegue prever.
2. **Só os pacientes que estão nas duas coortes:** a comparação justa. Com os mesmos pacientes, a
   diferença no erro vem só do histórico (anos antes do câncer × só depois do diagnóstico).

As duas são necessárias porque a coorte do `plano` tem pacientes diagnosticados há pouco, que estão
na fase mais cara do tratamento e costumam ser mais difíceis de prever. Comparando só a primeira,
não dá para saber se a diferença é do cenário ou desses pacientes.

## O que entregar

Basta um documento com os resultados:

- **Introdução e objetivo** (a PP1).
- **Dados:** a coorte de cada horizonte e cenário (e quantos pacientes estão nas duas coortes), os
  dois cenários, as limitações e a análise descritiva dos dados.
- **Metodologia:** modelos, perda, validação, hiperparâmetros escolhidos na grade e quantos pacientes
  ficaram de fora por terem menos de 24 meses de série, em cada cenário.
- **Resultados:** as métricas da seção "Métricas" (com as duas comparações entre os cenários) e os
  gráficos do passo 8, sempre comparados com as baselines.
- **Discussão:** a resposta à PP1 (até onde o custo é previsível: 1, 3 ou 5 anos?), qual cenário
  funciona melhor e para quem, e as limitações (a previsão vale para quem continua no plano e tem
  pelo menos 24 meses de série; COVID; inflação; itens sem valor).
