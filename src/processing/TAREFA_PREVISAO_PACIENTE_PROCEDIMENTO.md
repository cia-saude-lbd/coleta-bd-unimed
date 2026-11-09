# Tarefa de iniciação científica: GP_Custos_SERIH — continuação: previsão do custo do paciente com a contagem de procedimentos

*Versão — novembro/2026*

Esta tarefa **continua** a [TAREFA_PREVISAO_BOTTOM_UP.md](TAREFA_PREVISAO_BOTTOM_UP.md) (a "tarefa 1").

> **Por que esta tarefa:** a tarefa 1, que previu o custo de cada paciente olhando só a série de
> custo dele, **não deu bons resultados**. Esta tarefa é um novo teste: o modelo continua prevendo o
> custo mensal do paciente, mas agora também sabe **quantos procedimentos de cada tipo o paciente
> fez até a data de corte** (quantas quimioterapias, consultas, tomografias...).

**A metodologia é a MESMA da tarefa 1:** a pergunta, a série, a coorte, as datas, os dois cenários, a
divisão em treino, validação e teste, a grade, as métricas, os gráficos e a entrega. **Só muda o que o
modelo vê:** além do custo, a contagem de procedimentos de cada rótulo até a data de corte.

> **O resultado medido é o custo do PACIENTE**, exatamente como na tarefa 1: a pergunta de pesquisa
> (PP1) pergunta o custo projetado do paciente. As contagens são só informação a mais para prever esse
> custo.

## Pergunta de pesquisa (PP1)

*Dado o diagnóstico de câncer de pulmão, próstata e colorretal, qual é o custo total projetado
para o paciente no próximo ano e em horizontes mais longos (3 a 5 anos)?*

## Objetivo

| | tarefa 1 | esta tarefa |
|---|---|---|
| **uma série é** | 1 paciente | 1 paciente (igual) |
| **alvo** | custo do paciente no mês | custo do paciente no mês (igual) |
| **o modelo vê** | o custo do paciente até o corte | o custo até o corte **+ quantos itens de cada rótulo** (consulta, quimioterapia, tomografia...) o paciente teve até o corte **+ sexo, idade e tipo de câncer** (variáveis auxiliares) |

**A pergunta desta etapa:** saber o que o paciente fez até o corte (quantas quimioterapias, quantas
internações, quantas consultas...) **melhora** a previsão do custo dele, em relação à tarefa 1? Uma
explicação possível para os resultados ruins da tarefa 1: a série de custo sozinha não diz em que
fase do tratamento o paciente está, e as contagens dizem.

> **Por que não uma série por paciente × procedimento:** muitos procedimentos aparecem em pouquíssimos
> meses (radioterapia: 75% das séries teriam um único mês com custo). Prever o custo de cada
> procedimento de cada paciente teria pouquíssimo dado por série. Contar os procedimentos e usar a
> contagem como informação mantém o volume de dados da tarefa 1.

### Os dois cenários continuam

**Todo modelo continua sendo treinado e avaliado duas vezes**, exatamente como na tarefa 1:

| cenário | a série de custo **e as contagens** de cada paciente começam |
|---|---|
| **`plano`** | na entrada no plano (ou jan/2015): **todos os anos do paciente**, inclusive antes do câncer |
| **`sentinela`** | no mês do diagnóstico (a sentinela): **só depois do diagnóstico** |

No `sentinela`, os procedimentos de antes do diagnóstico também não são contados.

---

## Dados

Os mesmos da tarefa 1, em `/data/predicao-custo/custos/` na sumatra.

> **Atenção: os dados vão de janeiro/2015 a junho/2025. Eles acabam no MEIO de 2025.**
> 2025 nunca entra no treino nem na escolha dos hiperparâmetros; os 6 meses de 2025 servem só para
> o **teste extra**.

- **O alvo** é o mesmo da tarefa 1: o custo de cada paciente em cada mês (`series/mensal/`).
- **As contagens** vêm de `procedimentos/` (uma linha por item cobrado), colunas `id_pessoa`, `data` e
  `rotulo`: para cada paciente, mês e rótulo, **o número de itens**.
- **Todos os itens contam, com ou sem valor.** A taxa e o medicamento da quimioterapia, a diária da
  internação e o atendimento de urgência quase sempre vêm **sem valor**, mas dizem muito sobre o
  tratamento. Exemplo (pacientes com câncer de 1 dos 16 arquivos da base): meses de paciente com
  quimioterapia são 6.764 contando todos os itens e só 3.316 contando só os itens com valor; com
  urgência, 6.169 e 4.
- **O rótulo é o `rotulo`** que a base já traz: o mesmo da interface, dado pelas regras do
  processamento. Não há outro agrupamento. A única mudança: na base, a consulta vem com a
  especialidade (`consulta: urologia`, `consulta: cardiologia`...); **na contagem, todas viram uma só,
  `consulta`** (uma linha de código, tutorial da tarefa 2, seção 1). Os rótulos são fixos, iguais para todos:

| rótulo | o que entra | % do custo* |
|---|---|---|
| `consulta` | todas as consultas, de qualquer especialidade | 23,7 |
| `cirurgia e procedimentos` | os honorários sem outra regra (prostatectomia, linfadenectomia, colectomia, lobectomia...) | 22,6 |
| `internacao` | visita hospitalar, intensivista, UTI, diária | 7,2 |
| `radioterapia` | radioterapia, braquiterapia, acelerador linear, radiocirurgia | 6,8 |
| `tomografia` | tomografia | 6,6 |
| `outros: servico complementar` | serviços complementares que nenhuma regra classifica | 5,9 |
| `ressonancia` | ressonância | 4,3 |
| `ultrassom` | ultrassom, ecografia, doppler, inclusive os escritos "US ..." | 3,7 |
| `colonoscopia` | colonoscopia, retossigmoidoscopia, polipectomia de cólon | 2,2 |
| `medicina nuclear` | PET e cintilografia | 1,9 |
| `anatomopatologico` | anatomopatológico, imunoistoquímica, citopatológico, peça cirúrgica, linfonodos | 1,9 |
| `quimioterapia` | quimioterapia, antineoplásico (o medicamento vem sem valor: por isso parece barata) | 1,7 |
| `biopsia` | biópsia | 1,5 |
| `endoscopia` | endoscopia, polipectomia de esôfago, estômago ou duodeno | 1,0 |
| `exame cardiaco` | ECG, eletrocardiograma, Holter, ergométrico | 0,9 |
| `raio-x` | raio-x, radiografia | 0,8 |
| `fisioterapia` | fisioterapia | 0,8 |
| `vitaminas e ferro` | vitaminas, ferritina, ferro sérico, ácido fólico | 0,7 |
| `tireoide` | TSH, T3, T4 e outros exames de tireoide | 0,6 |
| `eletrolitos` | sódio, potássio, magnésio, cálcio, fósforo | 0,6 |
| `hemograma` | hemograma | 0,6 |
| `funcao hepatica` | transaminases, gama-GT, bilirrubina, fosfatase alcalina | 0,4 |
| `funcao renal` | creatinina, ureia, clearance | 0,4 |
| `marcador tumoral` | CEA, CA 125, CA 19-9, alfafetoproteína | 0,4 |
| `psa` | PSA (antígeno prostático) | 0,4 |
| `inflamacao` | proteína C reativa, VHS | 0,4 |
| `mamografia` | mamografia | 0,3 |
| `perfil lipidico` | colesterol, triglicérides, HDL, LDL | 0,3 |
| `cultura` | cultura, antibiograma | 0,3 |
| `glicemia` | glicose, glicemia, hemoglobina glicada | 0,3 |
| `hemoterapia` | transfusão, grupo sanguíneo, hemácias, plaquetaférese | 0,3 |
| `urina` | exames de urina | 0,2 |
| `broncoscopia` | broncoscopia | 0,2 |
| `coagulacao` | tempo de protrombina, TTPA, fibrinogênio, INR, D-dímero | 0,1 |
| `funcao pulmonar` | espirometria, prova de função pulmonar | 0,1 |
| `psicologia` | psicoterapia, psicologia | 0,0 |
| `urgencia` | urgência, emergência, pronto-socorro | 0,0 |
| `ecocardiograma` | ecocardiograma | — |
| `outros: material` | materiais que nenhuma regra classifica | sem valor |
| `outros: medicamento` | medicamentos que nenhuma regra classifica | sem valor |
| `outros: taxa` | taxas que nenhuma regra classifica | sem valor |
| `outros: gabarito` | gabaritos que nenhuma regra classifica | sem valor |
| `outros: diaria` | diárias que nenhuma regra classifica | sem valor |
| `outros` | itens sem tipo | sem valor |

  \* aproximado: pacientes `cancer_com_sentinela` de 1 dos 16 arquivos da base (1.361 pacientes),
  custo desde a entrada no plano. `ecocardiograma` está nas regras, mas não apareceu nesse arquivo.
  0,0 = menos de 0,05%. Nesse arquivo aparecem **43 rótulos** na contagem.

> **Atenção: a contagem usa TODOS os rótulos, inclusive os sem valor.** Os `outros: <tipo>`
> (material, medicamento, taxa, gabarito, diária) nunca têm custo, mas **entram na contagem**: muito
> material e medicamento num mês costuma indicar internação ou quimioterapia. O custo (o alvo) continua
> sendo só o dos itens com valor, como na tarefa 1. Não imputem valor nos itens sem valor.

- **Nada além do custo, da data, das contagens e das 3 variáveis auxiliares entra no modelo.**
  `pacientes.parquet` serve para montar a coorte, o câncer e o início das séries e para dar as
  variáveis auxiliares: **sexo** (`sexo`), **idade** (a partir de `data_nascimento`) e **tipo de câncer**
  (`cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`). Veja "Variáveis auxiliares" em Desenho.

---

## Desenho

### O que é igual à tarefa 1

Leiam de novo, na tarefa 1, as seções abaixo. **Tudo vale sem mudança:**

- **"O que é a data de corte"**;
- **"Quem entra: a coorte"**: os mesmos 4 critérios (um dos 3 cânceres; diagnóstico até o corte;
  continua no plano até jun/2025; pelo menos 24 meses de série no cenário). **A coorte de cada corte
  e cenário é a mesma da tarefa 1**, o que permite comparar as duas tarefas nos mesmos pacientes;
- **"Quais datas"**: os mesmos cortes de teste (31/12/2023, 31/12/2021, 31/12/2019 e o teste extra
  em 31/12/2024) e de validação (2020, 2021 e 2022 para 1 ano; 2018 para 3 anos); 5 anos usa os
  hiperparâmetros dos 3 anos; o teste extra usa os do 1 ano; paciente sem as datas cheias para a
  validação do seu horizonte usa os mesmos hiperparâmetros da validação de 1 ano;
- **"Divisão em treino, validação e teste"**: a sequência (validação → escolha → treino final →
  teste uma única vez), feita **separadamente para cada cenário**;
- as **duas comparações entre os cenários**: cada um com a sua coorte inteira, e só os pacientes
  que estão nas duas coortes.

### O que o modelo pode ver: só até a data de corte

> **As contagens nunca são previstas.** Para prever 2024 com corte em 31/12/2023, o modelo **não
> sabe** quantas quimioterapias o paciente vai fazer em 2024. Ele prevê o custo de 2024 só com o que
> o paciente teve **até 31/12/2023**: o custo e as contagens. Usar a contagem de um mês depois do
> corte é vazamento, e o resultado não vale.

Por isso só entram os modelos que aceitam informação **conhecida só no passado**. Os modelos de
séries temporais (AutoETS, AutoARIMA, Prophet) e o TimesFM precisariam das contagens também nos meses
futuros, para separar tendência, sazonalidade e ruído: **eles não rodam nesta tarefa**. Os
resultados deles na tarefa 1 entram só como comparação.

### Variáveis auxiliares: sexo, idade e tipo de câncer

Além do custo e das contagens, entram **3 variáveis auxiliares** do paciente:

| variável | coluna(s) no modelo | de onde vem | muda no tempo? |
|---|---|---|---|
| **sexo** | `sexo` (M = 1, F = 0; `I`, indeterminado, ~1% da base, fica vazio) | `pacientes.parquet`, coluna `sexo` | não |
| **idade** | `idade`: a idade, em anos, **no mês previsto** | `pacientes.parquet`, coluna `data_nascimento` | sim, mas é **conhecida** em qualquer mês |
| **tipo de câncer** | `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal` (0/1; o paciente pode ter mais de um) | `pacientes.parquet`, colunas de mesmo nome | não |

**Elas não são vazamento.** Diferente das contagens, o valor delas no futuro **é conhecido** na data de
corte: o sexo e o câncer não mudam, e a idade em mar/2024 se calcula em 31/12/2023 pela data de
nascimento. Por isso a idade entra **no mês previsto** (muda com `h`), não só na data de corte.

**Em que modelos ajudam:** nos que aprendem com **todos os pacientes juntos**: as árvores, o TabPFN e o
Timestral. Elas deixam o modelo diferenciar, por exemplo, um homem de 70 anos com câncer de próstata de
uma mulher de 50 anos com câncer de pulmão, com o mesmo histórico de custo. Nos modelos de séries
temporais com **uma série por paciente** (AutoETS, AutoARIMA, Prophet), elas não causam problema, mas
também quase não acrescentam: sexo e câncer são constantes dentro da série do próprio paciente, e a idade
só cresce 1 ano por ano (se confunde com a tendência). Esses modelos continuam fora desta tarefa por causa
das contagens (acima).

**Pacientes sem sexo (vazio ou `I`) ou sem data de nascimento**: deixem vazio (`NaN`). As árvores
lidam com vazio; no TabPFN, também. Anotem quantos são em cada corte e cenário.

### Exemplo: as linhas de um paciente

Para as árvores e o TabPFN a previsão é **direta** (tutorial da tarefa 2, seção 2): os atributos do paciente são
calculados **uma vez, na data de corte**, e cada linha é um mês à frente (`h`). Exemplo
**ilustrativo** (não é um paciente real), corte em 31/12/2023, só algumas colunas:

| id_pessoa | corte | `custo_lag1` (dez/23) | `custo_media_12m` | `n_12m_quimioterapia` | `n_12m_consulta` | `n_12m_internacao` | `h` | mês previsto | alvo: custo real (R$) | previsto (R$) |
|---|---|---|---|---|---|---|---|---|---|---|
| 123456 | 31/12/2023 | 2.400,00 | 1.850,00 | 18 | 9 | 0 | 1 | jan/2024 | 2.485,40 | 2.100,00 |
| 123456 | 31/12/2023 | 2.400,00 | 1.850,00 | 18 | 9 | 0 | 2 | fev/2024 | 2.400,00 | 2.050,00 |
| 123456 | 31/12/2023 | 2.400,00 | 1.850,00 | 18 | 9 | 0 | 3 | mar/2024 | 0,00 | 1.980,00 |
| ... | | | | | | | | | | |
| 123456 | 31/12/2023 | 2.400,00 | 1.850,00 | 18 | 9 | 0 | 12 | dez/2024 | 410,00 | 1.400,00 |

- As colunas de custo e de contagem são **as mesmas nas 12 linhas**: são o que se sabe no corte. Só
  mudam `h` e o mês do ano previsto.
- Cada linha também tem as variáveis auxiliares (não mostradas na tabela): `sexo` e
  `cancer_pulmao`/`cancer_prostata`/`cancer_colorretal`, **iguais nas 12 linhas**, e `idade`, **no mês
  previsto** (ex.: 67,1 em jan/2024 e 68,0 em dez/2024 para quem faz 68 anos em dezembro).
- Cada rótulo tem 3 colunas de contagem: os itens nos **últimos 3 meses**, nos **últimos 12 meses** e
  no **histórico inteiro** do cenário até o corte (`n_3m_...`, `n_12m_...`, `n_total_...`).
- **O treino** usa a mesma montagem com os **31/dez dos anos anteriores** como datas de corte (2016,
  2017...), com os alvos que já aconteceram até o corte. O modelo aprende, por exemplo, "com o que se
  sabia em dez/2018, quanto o paciente custou em mar/2019", sem nunca ver o futuro.
- A previsão continua **bottom-up**: o custo do paciente em cada ano e no horizonte inteiro (a resposta
  da PP1), o de cada câncer e o total são a soma dos meses previstos, como na tarefa 1.

No **Timestral**, a série de custo do paciente até o corte entra junto com **a série de contagens de
cada rótulo nos mesmos meses** (covariáveis do passado, tutorial da tarefa 2, seção 4). Ele usa as contagens para
prever o custo, mas não as prevê. As variáveis auxiliares entram como mais covariáveis: o sexo e o câncer
como séries constantes, e a idade mês a mês.

---

## Modelos

**Cada aluno roda os modelos da tarefa 1 que conseguem usar as contagens**, com a mesma divisão, e
compara com os próprios resultados da tarefa 1:

| Aluno(a) | Árvore | Fundacional | Modelos da tarefa 1 que não rodam aqui |
|---|---|---|---|
| Gabi | **LightGBM** | — | Prophet, TimesFM |
| Gabriel | **XGBoost** | **TabPFN** | AutoARIMA |
| Leandro | **CatBoost** | **Timestral** (Mistral) | AutoETS |
| **Todos** | **Baselines:** as da tarefa 1, sem rodar de novo (elas não usam contagens) | | |

- **Árvores e TabPFN:** previsão **direta**, um único modelo para todos os pacientes e todos os meses
  à frente (tutorial da tarefa 2, seções 2 e 3). Perda Tweedie nas árvores, como na tarefa 1.
- **Timestral:** o mesmo da tarefa 1 (tutorial da tarefa 1, seção 5.4), agora com as contagens como
  covariáveis do passado (tutorial da tarefa 2, seção 4), e com as variáveis auxiliares. Como o Leandro
  roda o Timestral **nas duas tarefas**, a diferença entre elas, nesse modelo, vem **só das contagens e
  das variáveis auxiliares**.
- **Hiperparâmetros:** a **mesma grade** da tarefa 1 (seção "Hiperparâmetros: Grid Search, com a
  mesma grade para todos"), só Grid Search, `SEED = 42`. Nas árvores, o `window_length` vira o nº de
  meses de custo anteriores (`lags`: 3, 6, 12); no TabPFN, `lags` (3, 6, 12); no Timestral, o tamanho
  do modelo (28M, 209M). A escolha usa o erro do **custo total do paciente** no horizonte, como na
  tarefa 1.
- **GPU:** se algum modelo precisar de GPU (o TabPFN e o Timestral ficam muito mais rápidos com ela),
  **avisem antes de rodar**: criamos uma máquina no RunPod.
- **Nenhum modelo vale a pena se não vencer as baselines.**

---

## Passo a passo

**Sigam estes passos na ordem.** Cada passo diz o que fazer, como fazer, o que salvar e quando ele
está pronto. O código está em **dois tutoriais**:

- [TUTORIAL_PREVISAO_PACIENTE_PROCEDIMENTO.md](TUTORIAL_PREVISAO_PACIENTE_PROCEDIMENTO.md), o
  **tutorial da tarefa 2**: as contagens, os atributos e os modelos desta tarefa;
- [TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), o **tutorial da tarefa 1**: o preparo (coorte,
  cenários, painel), as métricas e os modelos, que esta tarefa reaproveita sem mudança. A seção 0 do
  tutorial da tarefa 2 diz exatamente o que rodar dele antes.

Não há biblioteca nova além das da tarefa 1.

### Passo 1 — Ler os procedimentos

- A base é a mesma da tarefa 1 (**não deve ser alterada**). A novidade é `procedimentos/`:

| arquivo | para quê |
|---|---|
| `series/mensal/` | **o custo de cada paciente em cada mês**: o alvo, como na tarefa 1 |
| `procedimentos/` | **cada item cobrado, com o rótulo (`rotulo`)**: daqui saem as contagens |
| `pacientes.parquet` | a coorte, o câncer e o início das séries (como na tarefa 1) |

- A base de procedimentos é muito grande: leiam **um arquivo (bucket) por vez**, só com as colunas
  `id_pessoa`, `data` e `rotulo` (tutorial da tarefa 2, seção 1). Para contar, **não filtrem pelo custo**.

**Pronto quando:** conseguem contar os itens de cada rótulo de um paciente, mês a mês, com as
consultas juntadas em `consulta`.

### Passo 2 — Análise descritiva das contagens

Façam e guardem as figuras de:

1. **quantos itens de cada rótulo** os pacientes têm por ano, por câncer (os 15 rótulos mais
   frequentes);
2. **com valor × sem valor:** para cada rótulo, quantos meses de paciente têm algum item e quantos têm
   algum item com valor (é o que a contagem acrescenta ao custo);
3. **contagem até o corte × custo depois do corte:** no corte 31/12/2023, o custo de cada paciente em
   2024 contra o nº de itens de cada rótulo nos 12 meses até o corte (correlação de Spearman, os 15
   rótulos mais correlacionados), por câncer;
4. **itens por mês antes e depois do diagnóstico** (de −24 a +60 meses da sentinela), para
   quimioterapia, radioterapia, internação, consulta e tomografia, por câncer.

**Pronto quando:** as 4 figuras estão salvas, cada uma com 1 ou 2 frases do que mostram.

### Passo 3 — Montar as contagens e os atributos de cada data de corte e cenário

Com o código das seções 4.2 a 4.4 do tutorial da tarefa 1 e das seções 1 e 2 do tutorial da tarefa 2, para **cada
data de corte** (as de teste e as de validação) e **cada cenário**:

1. a coorte, `STARTS`, o painel mensal e o real do paciente (`test`), exatamente como na tarefa 1;
2. `count_items(...)` e `scenario_counts(...)`: os itens de cada rótulo por paciente e mês, só a
   partir do início da série no cenário;
3. `origin_features(...)`: os atributos de cada paciente na data de corte;
4. as **variáveis auxiliares** (seção "Variáveis auxiliares" em Desenho): `sexo` e
   `cancer_pulmao`/`cancer_prostata`/`cancer_colorretal` juntados por `id_pessoa`, e `idade` calculada
   **para cada linha** com o mês previsto (`(mês previsto − data_nascimento)` em anos).

Anotem, para cada corte e cenário: nº de pacientes, nº de rótulos, nº de colunas de atributos e nº de
pacientes sem sexo ou sem data de nascimento (vão para o documento de resultados).

**Pronto quando:**

- os pacientes com atributos em cada corte e cenário são **os mesmos** do treino da tarefa 1;
- **nenhuma contagem depois do corte** entra nos atributos (confiram o maior mês usado);
- a `idade` muda com `h` (é a do mês previsto) e o `sexo` e o câncer são iguais em todas as linhas do
  paciente;
- `direct_table(...)` não tem nenhum alvo depois do corte.

### Passo 4 — Baselines

**Não precisam rodar de novo:** usem `metricas_baselines.csv` da tarefa 1. As baselines não usam
contagens, e a coorte e as datas são as mesmas.

**Pronto quando:** a tabela das baselines da tarefa 1 está pronta para comparar.

### Passo 5 — Escolher os hiperparâmetros na validação

Igual ao passo 5 da tarefa 1, com o código da seção 5 do tutorial da tarefa 2:

1. **Grid Search** com a mesma grade da tarefa 1, sem mudar os valores (`window_length` = `lags`);
2. para cada combinação, em cada corte de validação: treinem só com o que se sabe até aquele corte,
   prevejam e meçam o erro do custo total do paciente no horizonte;
3. tirem a **média** dos cortes de validação;
4. escolham a combinação com o **menor MAE do custo total do paciente no horizonte**; o erro do
   montante desempata.

**Salvar:** `hiperparametros_<modelo>_contagens.csv` com **todas** as combinações testadas.

**Pronto quando:** cada modelo tem a combinação escolhida para cada cenário e horizonte.

### Passo 6 — Treino final e previsão do teste

Igual ao passo 6 da tarefa 1, com o código das seções 3 e 4 do tutorial da tarefa 2:

1. com a combinação escolhida, treinem **de novo com tudo até a data de corte do teste**;
2. prevejam o horizonte **uma única vez**;
3. salvem no formato padrão (tutorial da tarefa 1, seção 4.6), como
   `previsoes_<modelo>_<cenario>_<horizonte>_contagens.parquet`;
4. **teste extra:** com os hiperparâmetros do 1 ano, treino até 31/12/2024, previsão de jan a
   jun/2025.

**Não voltem ao passo 5 depois de ver o teste.**

**Pronto quando:** existem as previsões de teste de cada modelo, cenário e horizonte (por modelo, 2
cenários × 4 testes = 8 arquivos).

### Passo 7 — Calcular as métricas

Com o código das seções 4.7 e 4.8 do tutorial da tarefa 1 e da seção 6 do tutorial da tarefa 2:

1. somem os meses: o custo de cada paciente **em cada ano** e **no horizonte inteiro** (a resposta da
   PP1), como na tarefa 1;
2. calculem **as mesmas métricas da tarefa 1** (passo 7 dela): no total e por câncer, por tempo desde
   o diagnóstico e por ano do horizonte, nas **duas comparações entre os cenários**;
3. **tarefa 1 × esta tarefa:** para o mesmo modelo, cenário, horizonte e coorte, o erro do custo do
   paciente nas duas tarefas.

**Salvar:** `metricas_<modelo>_contagens.csv`, com as mesmas colunas da tarefa 1.

**Pronto quando:** dá para comparar, na mesma tabela, os seus modelos nas duas tarefas, as
baselines e os dois cenários.

### Passo 8 — Gráficos

Os mesmos 5 gráficos do passo 8 da tarefa 1, e mais 2:

6. **Tarefa 1 × esta tarefa:** erro do custo total do paciente em 1, 3 e 5 anos, por modelo e
   cenário;
7. **Quais procedimentos mais pesam:** a importância de cada rótulo na previsão (as 3 colunas de
   contagem do rótulo somadas), os 15 maiores, nas árvores (tutorial da tarefa 2, seção 6).

**Pronto quando:** os 7 gráficos estão salvos, com título, eixos em R$ e legenda.

### Passo 9 — Interpretar os resultados

Os mesmos itens do passo 9 da tarefa 1, e mais:

1. **Árvores:** SHAP (`shap.TreeExplainer`) com os nomes das colunas (`feature_names`): quais
   contagens aumentam e quais diminuem o custo previsto? E quanto pesam o sexo, a idade e o tipo de
   câncer perto das contagens?
2. **Timestral:** a diferença entre as duas tarefas, no mesmo modelo, é o efeito das contagens e das
   variáveis auxiliares.
3. respondam por escrito: **saber os procedimentos até o corte melhorou a previsão do custo do
   paciente em relação à tarefa 1? Em qual cenário, horizonte e para quem?**

**Pronto quando:** as respostas estão escritas, cada uma apoiada numa tabela ou num gráfico.

### Passo 10 — Documento com os resultados

Escrevam o documento com os resultados, como na seção "O que entregar".

---

## Métricas

**As mesmas da tarefa 1** (seção "Métricas"), sempre em R$, calculadas no **custo do paciente**.

- As **duas comparações entre os cenários** continuam: cada um com a sua coorte inteira, e só os
  pacientes que estão nas duas coortes.
- **Tarefa 1 × esta tarefa** usa sempre a mesma coorte, o mesmo cenário, horizonte e modelo: a
  diferença no erro vem das contagens e das variáveis auxiliares (no Timestral, só delas; nas árvores e
  no TabPFN, também da previsão direta no lugar da recursiva).

## O que entregar

Basta um documento com os resultados:

- **Introdução e objetivo:** a PP1, os resultados da tarefa 1 (que motivaram esta tarefa) e a
  pergunta desta etapa: saber os procedimentos até o corte melhora a previsão?
- **Dados:** os rótulos, a contagem com e sem valor, e a análise descritiva das contagens.
- **Metodologia:** os atributos na data de corte, as variáveis auxiliares (sexo, idade no mês previsto
  e tipo de câncer) e por que não são vazamento, a previsão direta (árvores e TabPFN), as covariáveis do
  passado (Timestral), a validação e os hiperparâmetros escolhidos na grade.
- **Resultados:** as métricas (com as duas comparações entre os cenários e a comparação com a
  tarefa 1) e os gráficos do passo 8, sempre comparados com as baselines.
- **Discussão:** as contagens melhoraram a resposta à PP1? Quais procedimentos mais pesam? As
  limitações:
  - o modelo não sabe o que o paciente vai fazer depois do corte (uma quimioterapia que começa em
    2024 não está nas contagens);
  - no horizonte de 5 anos (corte 31/12/2019), o treino da previsão direta só tem alvos até 3 anos à
    frente, e no `sentinela` há poucos pacientes nos cortes de treino mais antigos;
  - o custo é só o dos itens com valor (o medicamento da quimioterapia não tem valor);
  - a previsão vale para quem continua no plano e tem pelo menos 24 meses de série;
  - COVID; inflação.
