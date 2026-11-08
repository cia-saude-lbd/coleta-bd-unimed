# Tarefa de iniciação científica: GP_Custos_SERIH — continuação: previsão do custo por paciente e grupo de procedimento

*Versão — novembro/2026*

Esta tarefa **continua** a [TAREFA_PREVISAO_BOTTOM_UP.md](TAREFA_PREVISAO_BOTTOM_UP.md) (a "tarefa 1").

> **Por que esta tarefa:** a tarefa 1, que previu o custo de cada paciente olhando só a série de
> custo dele, **não deu bons resultados**. Esta tarefa é um novo teste: prever o custo de cada
> procedimento do paciente e somar.

**A metodologia é a MESMA da tarefa 1:** a pergunta, os dados, a coorte, as datas, os dois cenários,
a divisão em treino, validação e teste, os modelos, a grade, as métricas, os gráficos e a entrega.
**Só muda a forma de prever:** em vez de prever o custo do **paciente**, o modelo prevê o custo de
cada **procedimento (grupo) do paciente**. No fim, a previsão dos procedimentos de cada paciente é
**somada (bottom-up)** e dá o custo daquele paciente nos anos futuros.

> **O resultado medido é o custo do PACIENTE, não o do procedimento.** A pergunta de pesquisa (PP1)
> pergunta o custo projetado **do paciente**: por isso as métricas, a escolha dos hiperparâmetros e
> a comparação com a tarefa 1 usam sempre a soma dos procedimentos de cada paciente. A previsão por
> procedimento é só o caminho para chegar nesse custo.

## Pergunta de pesquisa (PP1)

*Dado o diagnóstico de câncer de pulmão, próstata e colorretal, qual é o custo total projetado
para o paciente no próximo ano e em horizontes mais longos (3 a 5 anos)?*

## Objetivo

Na tarefa 1, cada série era **um paciente**: o custo total dele em cada mês. Agora, cada série é
**um paciente com um grupo de procedimento**: o custo daquele grupo para aquele paciente em cada mês.
O alvo continua sendo o **custo mensal** (R$).

| | tarefa 1 | esta tarefa |
|---|---|---|
| **uma série é** | 1 paciente | 1 paciente × 1 grupo de procedimento |
| **alvo** | custo do paciente no mês | custo do grupo, para o paciente, no mês |
| **exemplo** | paciente 123456 | paciente 123456 × quimioterapia; 123456 × consulta; 123456 × tomografia |

A previsão continua **bottom-up**, agora com um nível a mais: o modelo prevê cada grupo de cada
paciente, mês a mês; a soma dos grupos dá o custo do paciente no mês; a soma dos meses dá o custo
total projetado do paciente (a resposta da PP1); e daí o de cada câncer e o total.

```
paciente × grupo × mês  →  paciente × mês  →  paciente × horizonte (PP1)  →  câncer  →  total
```

**A pergunta desta etapa:** prever cada grupo de procedimento separadamente e somar **melhora** a
previsão do custo do paciente, em relação à tarefa 1? Uma explicação possível para os resultados
ruins da tarefa 1: quimioterapia, radioterapia, consultas e exames têm ritmos muito diferentes, e
somados numa série só esses ritmos se misturam.

### Os dois cenários continuam

**Todo modelo continua sendo treinado e avaliado duas vezes**, exatamente como na tarefa 1:

| cenário | as séries de cada paciente (todos os grupos dele) começam |
|---|---|
| **`plano`** | na entrada no plano (ou jan/2015): **todos os anos do paciente**, inclusive antes do câncer |
| **`sentinela`** | no mês do diagnóstico (a sentinela): **só depois do diagnóstico** |

Todas as séries de um paciente começam no mesmo mês, o início do cenário, e não no primeiro mês em
que o grupo aparece.

---

## Dados

Os mesmos da tarefa 1, em `/data/predicao-custo/custos/` na sumatra.

> **Atenção: os dados vão de janeiro/2015 a junho/2025. Eles acabam no MEIO de 2025.**
> 2025 nunca entra no treino nem na escolha dos hiperparâmetros; os 6 meses de 2025 servem só para
> o **teste extra**.

- **De onde vem a série:** `procedimentos/` (uma linha por item cobrado), colunas `id_pessoa`,
  `data`, `rotulo`, `procedimento`, `tipo` e `custo`. O custo de cada grupo em cada mês é a **soma
  do `custo`** dos itens daquele grupo no mês.
- **O grupo do procedimento** parte do `rotulo` que a base já traz (o mesmo da interface), juntado
  em **16 grupos** pela função `task_group` do tutorial (seção 6.1). Os grupos são fixos, iguais
  para todos:

| grupo | o que entra | % do custo* |
|---|---|---|
| `consulta` | todas as consultas (`consulta: <especialidade>` vira só `consulta`) | 25 |
| `cirurgia e procedimentos` | os honorários que não têm grupo (prostatectomia, linfadenectomia, colectomia, lobectomia...) | 23 |
| `internacao` | internação | 7 |
| `radioterapia` | radioterapia | 6 |
| `tomografia` | tomografia | 6 |
| `outros exames` | os demais serviços complementares sem grupo | 6 |
| `laboratorio` | hemograma, glicemia, perfil lipídico, função renal e hepática, tireoide, eletrólitos, inflamação, coagulação, urina, cultura, vitaminas e ferro, hemoterapia | 5 |
| `ressonancia` | ressonância | 4 |
| `ultrassom` | ultrassom, inclusive os escritos "US ..." | 4 |
| `endoscopia` | colonoscopia, endoscopia, broncoscopia e polipectomia | 3 |
| `medicina nuclear` | PET e cintilografia | 2 |
| `anatomopatologico` | anatomopatológico, imunoistoquímica, peça cirúrgica, linfonodos | 2 |
| `quimioterapia` | quimioterapia (o medicamento vem sem valor: por isso parece barata) | 2 |
| `biopsia` | biópsia | 1 |
| `marcador tumoral e psa` | PSA, CEA, CA 19-9... | 1 |
| `demais` | exame cardíaco, raio-x, fisioterapia, mamografia, função pulmonar, psicologia, urgência | 3 |

  \* aproximado, nos pacientes com CID de pulmão, próstata ou colorretal de 1 dos 16 arquivos da
  base.
- **Itens sem valor** (material, medicamento, taxa, diária, gabarito: ~59% das cobranças) não têm
  custo e não entram em nenhum grupo, como na tarefa 1. Não imputem.
- **Conferência:** a soma dos grupos de um paciente num mês é **igual** ao `custo` daquele mês em
  `series/mensal/` (a série da tarefa 1).
- **Nada além do custo, da data e do grupo entra no modelo.** `pacientes.parquet` serve só para
  montar a coorte, o câncer e o início das séries.

---

## Desenho

### O que é igual à tarefa 1

Leiam de novo, na tarefa 1, as seções abaixo. **Tudo vale sem mudança:**

- **"O que é a data de corte"**;
- **"Quem entra: a coorte"**: os mesmos 4 critérios (um dos 3 cânceres; diagnóstico até o corte;
  continua no plano até jun/2025; pelo menos 24 meses de série no cenário). **A coorte de cada corte
  e cenário é a mesma da tarefa 1**: o mínimo de 24 meses é contado no paciente (todas as séries dele
  começam no mesmo mês). Isso permite comparar as duas tarefas nos mesmos pacientes;
- **"Quais datas"**: os mesmos cortes de teste (31/12/2023, 31/12/2021, 31/12/2019 e o teste extra
  em 31/12/2024) e de validação (2020, 2021 e 2022 para 1 ano; 2018 para 3 anos); 5 anos usa os
  hiperparâmetros dos 3 anos; o teste extra usa os do 1 ano; paciente sem as datas cheias para a
  validação do seu horizonte usa os mesmos hiperparâmetros da validação de 1 ano;
- **"Divisão em treino, validação e teste"**: os exemplos e a sequência (validação → escolha →
  treino final → teste uma única vez), feita **separadamente para cada cenário**;
- as **duas comparações entre os cenários**: cada um com a sua coorte inteira, e só os pacientes
  que estão nas duas coortes.

### Exemplo: as linhas de um paciente

Agora cada paciente tem **várias séries**, uma por grupo. Exemplo **ilustrativo** (não é um paciente
real), no teste extra, só 3 meses de cada parte para caber:

| id_pessoa | grupo | mes | custo real (R$) | uso | previsto (R$) |
|---|---|---|---|---|---|
| 123456 | quimioterapia | 2024-10-01 | 2.400,00 | treino | |
| 123456 | quimioterapia | 2024-11-01 | 2.400,00 | treino | |
| 123456 | quimioterapia | 2024-12-01 | 0,00 | treino | |
| 123456 | quimioterapia | 2025-01-01 | 2.400,00 | teste | 1.900,00 |
| 123456 | quimioterapia | 2025-02-01 | 2.400,00 | teste | 1.850,00 |
| 123456 | quimioterapia | 2025-03-01 | 0,00 | teste | 1.800,00 |
| 123456 | consulta | 2024-10-01 | 85,40 | treino | |
| 123456 | consulta | 2024-11-01 | 0,00 | treino | |
| 123456 | consulta | 2024-12-01 | 85,40 | treino | |
| 123456 | consulta | 2025-01-01 | 85,40 | teste | 60,00 |
| 123456 | consulta | 2025-02-01 | 0,00 | teste | 58,00 |
| 123456 | consulta | 2025-03-01 | 85,40 | teste | 57,00 |
| 123456 | tomografia | 2024-10-01 | 0,00 | treino | |
| 123456 | tomografia | 2024-11-01 | 410,00 | treino | |
| 123456 | tomografia | 2024-12-01 | 0,00 | treino | |
| 123456 | tomografia | 2025-01-01 | 0,00 | teste | 140,00 |
| 123456 | tomografia | 2025-02-01 | 410,00 | teste | 135,00 |
| 123456 | tomografia | 2025-03-01 | 0,00 | teste | 130,00 |

- O custo do paciente em jan/2025 é a soma dos grupos: real 2.400,00 + 85,40 + 0,00 = **R$ 2.485,40**;
  previsto 1.900,00 + 60,00 + 140,00 = **R$ 2.100,00**. É esse custo do paciente (e a soma dele no
  horizonte) que responde a PP1 e que é comparado com a tarefa 1.
- Os meses sem o grupo valem **0** e precisam estar na tabela, como na tarefa 1.

### Quais grupos têm série

Para cada data de corte, **um paciente tem série de um grupo se teve algum custo daquele grupo até
a data de corte** (no histórico do cenário). Isso é fixo, não muda entre alunos.

- Grupos que o paciente **nunca teve até o corte** não têm série: **o previsto deles é 0**. Se o
  paciente começar um grupo novo depois do corte (ex.: radioterapia em 2024), o custo real desse
  grupo **entra no real do paciente**, e o erro aparece. Não dá para prever, só com o histórico, um
  procedimento que o paciente nunca fez: isso é uma limitação desta etapa e vai para o documento de
  resultados (figura 5 do passo 2).
- Por isso, no `sentinela`, um grupo que o paciente só teve antes do diagnóstico não tem série; no
  `plano`, tem.
- Paciente da coorte sem nenhum custo até o corte não tem nenhuma série: o previsto dele é 0 (na
  tarefa 1 ele tinha uma série toda zerada, e o previsto também era 0 nas baselines).
- **O real de cada paciente** no teste é o da tarefa 1 (`series/mensal/`), com **todos** os grupos,
  inclusive os novos.

---

## Modelos

**Os mesmos da tarefa 1, com a mesma divisão** (cada aluno compara com os próprios resultados da
tarefa 1):

| Aluno(a) | Séries temporais | Fundacional | Árvore |
|---|---|---|---|
| Gabi | **Prophet** | **Chronos-Bolt** | **LightGBM** |
| Gabriel | **AutoARIMA** (sktime) | **TabPFN** | **XGBoost** |
| Leandro | **AutoETS** (sktime) | **TimesFM** | **CatBoost** |
| **Todos** | **Baselines:** média dos últimos 12 meses e último ano repetido | | |

O que muda em cada família:

- **Séries temporais e fundacionais (Chronos, TimesFM):** um modelo por série, ou seja, um por
  **paciente × grupo**. São várias vezes mais séries que na tarefa 1: vai demorar mais.
- **Árvores e TabPFN:** **um modelo por grupo**, treinado com as séries de **todos os pacientes
  daquele grupo** (um modelo para quimioterapia, um para consulta...). Assim cada modelo aprende o
  ritmo do seu grupo. Dentro de cada grupo, o código é exatamente o da tarefa 1.
- **Baselines:** rodam por série e são somadas por paciente. **Somadas, elas dão exatamente o
  resultado da tarefa 1** (a média dos últimos 12 meses de cada grupo, somada, é a média do total).
  Isso serve de conferência do passo 3.
- **Hiperparâmetros:** a **mesma grade** da tarefa 1 (seção "Hiperparâmetros: Grid Search, com a
  mesma grade para todos"), só Grid Search, `SEED = 42`. Cada combinação vale para **todos os
  grupos** do modelo, e a escolha usa o erro do **custo total do paciente** no horizonte (a soma dos
  grupos), como na tarefa 1.
- **GPU:** se algum modelo precisar de GPU, **avisem antes de rodar**: criamos uma máquina no RunPod.
  Se a quantidade de séries deixar algum modelo lento demais, avisem também.
- **Nenhum modelo vale a pena se não vencer as baselines.**

---

## Passo a passo

**Sigam estes passos na ordem.** Cada passo diz o que fazer, como fazer, o que salvar e quando ele
está pronto. O código está no [TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), seção 6 (que usa o
preparo da seção 4 e os modelos da seção 5). Não há biblioteca nova além das da tarefa 1.

### Passo 1 — Ler os procedimentos

- A base é a mesma da tarefa 1 (**não deve ser alterada**). A novidade é `procedimentos/`:

| arquivo | para quê |
|---|---|
| `procedimentos/` | **o custo de cada item cobrado, com o grupo (`rotulo`)**: daqui sai a série paciente × grupo |
| `series/mensal/` | o custo total do paciente no mês: o **real** do paciente e a conferência da soma dos grupos |
| `pacientes.parquet` | a coorte, o câncer e o início das séries (como na tarefa 1) |

- A base de procedimentos é muito grande: leiam **um arquivo (bucket) por vez**, só com as colunas
  `id_pessoa`, `data`, `rotulo`, `procedimento`, `tipo` e `custo`, e só os itens com valor
  (tutorial, seção 6.1).

**Pronto quando:** conseguem ler os procedimentos de um paciente e juntar nos 16 grupos com
`task_group` (seção "Dados").

### Passo 2 — Análise descritiva dos grupos

Façam e guardem as figuras de:

1. **quanto do custo vem de cada grupo**, por câncer (os 10 grupos mais caros e "demais");
2. quantos grupos cada paciente tem (quantas séries por paciente), por câncer;
3. % de meses com custo por série paciente × grupo, comparado com a % da tarefa 1 (as séries por
   grupo têm mais zeros);
4. **custo médio por mês antes e depois do diagnóstico** (de −24 a +60 meses da sentinela), para os
   5 grupos mais caros, por câncer;
5. **grupos novos depois do corte:** no corte 31/12/2023, quanto do custo real de 2024 vem de grupos
   que o paciente não teve até o corte, em cada cenário (é o custo que esta abordagem não consegue
   prever).

**Pronto quando:** as 5 figuras estão salvas, cada uma com 1 ou 2 frases do que mostram.

### Passo 3 — Montar as séries paciente × grupo de cada data de corte e cenário

Com o código da seção 6.2 do tutorial, para **cada data de corte** (as de teste e as de validação)
e **cada cenário**:

1. a coorte, `STARTS` e o painel mensal da tarefa 1 (seções 4.2 a 4.4), que dão a coorte de cada
   cenário, `common` e o real do paciente (`test`);
2. `group_panel(...)`: o custo de cada paciente × grupo em cada mês, desde o início do cenário, com
   os meses sem o grupo = 0;
3. `group_history(...)`: o treino (meses até o corte), só dos pacientes com 24 meses ou mais de série
   e só dos grupos que o paciente teve até o corte.

Anotem, para cada corte e cenário: nº de séries, nº médio de grupos por paciente e nº de séries por
grupo (vão para o documento de resultados).

**Pronto quando:**

- a soma dos grupos de cada paciente × mês **bate** com `series/mensal/` (tutorial, seção 6.2);
- os pacientes do treino de cada cenário são **os mesmos** da tarefa 1 (menos os que não tiveram
  nenhum custo até o corte).

### Passo 4 — Baselines

Com o código da seção 6.3 do tutorial, rodem as **2 baselines** por série, em todos os cortes, nos
dois cenários, e somem por paciente.

**Pronto quando:** as métricas das baselines somadas por paciente são **iguais** às da tarefa 1. Se
não forem, há erro na montagem das séries (passo 3). Salvem em `metricas_baselines_grupo.csv`.

### Passo 5 — Escolher os hiperparâmetros na validação

Igual ao passo 5 da tarefa 1, com o código da seção 6.4 do tutorial:

1. **Grid Search** com a mesma grade da tarefa 1, sem mudar os valores;
2. para cada combinação, em cada corte de validação: treinem (um modelo por série ou um por grupo,
   conforme a família), prevejam, **somem os grupos por paciente** e meçam o erro do custo total
   do paciente no horizonte;
3. tirem a **média** dos cortes de validação;
4. escolham a combinação com o **menor MAE do custo total do paciente no horizonte**; o erro do
   montante desempata.

**Salvar:** `hiperparametros_<modelo>_grupo.csv` com **todas** as combinações testadas.

**Pronto quando:** cada modelo tem a combinação escolhida para cada cenário e horizonte.

### Passo 6 — Treino final e previsão do teste

Igual ao passo 6 da tarefa 1:

1. com a combinação escolhida, treinem **de novo com tudo até a data de corte do teste**;
2. prevejam o horizonte **uma única vez**;
3. salvem no formato padrão **com a coluna `grupo`**, como
   `previsoes_<modelo>_<cenario>_<horizonte>_grupo.parquet`;
4. **teste extra:** com os hiperparâmetros do 1 ano, treino até 31/12/2024, previsão de jan a
   jun/2025.

**Não voltem ao passo 5 depois de ver o teste.**

**Pronto quando:** existem as previsões de teste de cada modelo, cenário e horizonte (24 arquivos
por aluno, como na tarefa 1).

### Passo 7 — Calcular as métricas

Com o código da seção 6.5 do tutorial:

1. **bottom-up:** somem a previsão dos grupos de cada paciente: o custo previsto do paciente **em
   cada mês**; depois, como na tarefa 1, em cada ano e no horizonte inteiro (a resposta da PP1);
2. com esse custo do paciente, calculem **as mesmas métricas da tarefa 1** (passo 7 dela): no total
   e por câncer, por tempo desde o diagnóstico e por ano do horizonte, nas **duas comparações entre
   os cenários**;
3. **tarefa 1 × esta tarefa:** para o mesmo modelo, cenário, horizonte e coorte, o erro do custo do
   paciente nas duas tarefas.

**Salvar:** `metricas_<modelo>_grupo.csv`, com as mesmas colunas da tarefa 1.

**Pronto quando:** dá para comparar, na mesma tabela, os seus modelos nas duas tarefas, as
baselines e os dois cenários.

### Passo 8 — Gráficos

Os mesmos 5 gráficos do passo 8 da tarefa 1, com o custo do paciente (a soma dos grupos), e mais 1:

6. **Tarefa 1 × esta tarefa:** erro do custo total do paciente em 1, 3 e 5 anos, por modelo e
   cenário.

**Pronto quando:** os 6 gráficos estão salvos, com título, eixos em R$ e legenda.

### Passo 9 — Interpretar os resultados

Os mesmos itens do passo 9 da tarefa 1, e mais:

1. **quanto do erro vem de grupos novos** depois do corte (figura 5 do passo 2)?
2. respondam por escrito: **prever por procedimento e somar por paciente melhorou a previsão do
   custo do paciente em relação à tarefa 1? Em qual cenário, horizonte e para quem?**

**Pronto quando:** as respostas estão escritas, cada uma apoiada numa tabela ou num gráfico.

### Passo 10 — Documento com os resultados

Escrevam o documento com os resultados, como na seção "O que entregar".

---

## Métricas

**As mesmas da tarefa 1** (seção "Métricas"), sempre em R$, calculadas no **custo do paciente**:
a soma (bottom-up) da previsão dos grupos dele. **Nada é medido por procedimento**, porque a PP1
pergunta o custo do paciente: o que se mede e se compara é o custo do paciente, como na tarefa 1.

- As **duas comparações entre os cenários** continuam: cada um com a sua coorte inteira, e só os
  pacientes que estão nas duas coortes.
- **Tarefa 1 × esta tarefa** usa sempre a mesma coorte, o mesmo cenário, horizonte e modelo: a
  diferença no erro vem só de prever por grupo.

## O que entregar

Basta um documento com os resultados:

- **Introdução e objetivo:** a PP1, os resultados da tarefa 1 (que motivaram esta tarefa) e a
  pergunta desta etapa: prever por procedimento e somar por paciente melhora?
- **Dados:** os grupos de procedimento, quantas séries por cenário e corte, e a análise descritiva
  dos grupos.
- **Metodologia:** a série paciente × grupo, quais grupos têm série, um modelo por série ou por
  grupo, a validação e os hiperparâmetros escolhidos na grade.
- **Resultados:** as métricas (com as duas comparações entre os cenários e a comparação com a
  tarefa 1) e os gráficos do passo 8, sempre comparados com as baselines.
- **Discussão:** prever por procedimento e somar por paciente melhorou a resposta à PP1? As
  limitações (grupos novos depois do corte têm previsto 0; itens sem valor, como o medicamento da
  quimioterapia; a previsão vale para quem continua no plano e tem pelo menos 24 meses de série;
  COVID; inflação).
