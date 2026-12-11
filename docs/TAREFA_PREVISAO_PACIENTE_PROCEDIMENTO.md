# Tarefa de iniciação científica: GP_Custos_SERIH — continuação: previsão do custo por grupo de procedimento e por paciente × grupo

*Versão — novembro/2026*

Esta tarefa **continua** a [TAREFA_PREVISAO_BOTTOM_UP.md](TAREFA_PREVISAO_BOTTOM_UP.md) (a "tarefa 1").

> **Por que esta tarefa:** a tarefa 1, que previu o custo de cada paciente olhando só a série de
> custo dele, **não deu bons resultados**. O custo de um paciente mistura partes que se comportam de
> jeitos muito diferentes: consultas e exames quase todo mês, valores baixos; internação e cirurgia
> em poucos meses, valores altos. Esta tarefa separa o custo pelos **8 grupos de procedimento** e
> testa se prever cada parte separada funciona melhor.

**A metodologia é a MESMA da tarefa 1:** a pergunta, a coorte, as datas, a divisão em treino,
validação e teste, **os mesmos modelos**, o mesmo código de séries temporais, a grade, as métricas,
os gráficos e a entrega. **Mudam quatro coisas:**

1. **só o cenário `sentinela`**: as séries começam no diagnóstico;
2. **o que é uma série**: em vez de uma série por paciente, há duas partes (abaixo);
3. na parte 2, **o modelo também vê quem é o paciente**: sexo, idade, tipo de câncer, meses desde o
   diagnóstico e comorbidades até o corte;
4. **vocês explicam o modelo**: quais variáveis mais ajudam a prever o custo, e como cada uma mexe
   nele (passo 9).

## Pergunta de pesquisa (PP1)

*Dado o diagnóstico de câncer de pulmão, próstata e colorretal, qual é o custo total projetado
para o paciente no próximo ano e em horizontes mais longos (3 a 5 anos)?*

## Objetivo

As duas partes usam os mesmos dados, modelos e datas. Muda o que é **uma série**:

| | tarefa 1 | parte 1: grupo de procedimento | parte 2: paciente × grupo |
|---|---|---|---|
| **cenários** | `plano` e `sentinela` | só `sentinela` | só `sentinela` |
| **uma série é** | 1 paciente | 1 câncer × 1 grupo: o custo do grupo **somado nos pacientes da coorte** | 1 paciente × 1 grupo: o custo do paciente naquele grupo |
| **quantas séries** | 1 por paciente | 3 cânceres × 8 grupos = **24** | **8 por paciente** |
| **alvo** | custo do paciente no mês | custo do grupo no mês, no câncer | custo do paciente no grupo, no mês |
| **o modelo vê** | o custo até o corte | o custo do grupo até o corte | o custo do grupo até o corte **+ variáveis do paciente** |
| **resultado** | custo do paciente | **custo de cada grupo** (montante) | **custo do paciente** = a soma dos 8 grupos previstos |

**As perguntas desta etapa:**

1. **Parte 1:** o custo de cada grupo (somado nos pacientes) é previsível? Quais grupos sim, quais
   não?
2. **Parte 2:** prever cada grupo do paciente separado e somar **melhora** a previsão do custo do
   paciente, em relação à tarefa 1?
3. **Parte 1 × parte 2:** para o custo de cada grupo e câncer, é melhor prever a soma direto (parte 1)
   ou somar as previsões dos pacientes (parte 2)?
4. **Quais variáveis** do paciente mais explicam o custo previsto, e em que direção (aumentam ou
   diminuem)?

### Só o cenário `sentinela`

Na tarefa 1, cada modelo rodou em dois cenários (`plano` e `sentinela`). **Nesta tarefa só existe o
`sentinela`:** todas as séries começam no mês do diagnóstico (a sentinela, o primeiro vestígio de
câncer). Os meses antes do diagnóstico não entram.

A análise descritiva da tarefa 1 mostrou por quê: o custo médio por paciente-mês é baixo e estável
até poucos meses antes da sentinela, tem um pico forte no mês dela e depois cai para um patamar mais
alto que o de antes. O custo depois do diagnóstico é outro processo; o histórico antes dele pouco diz
sobre o que vem depois.

Por isso, nesta tarefa:

- a coorte é a do `sentinela` da tarefa 1 (pelo menos 24 meses desde o diagnóstico na data de corte);
- não há comparação entre cenários;
- a comparação com a tarefa 1 usa só os resultados `sentinela` dela.

---

## Dados

Os mesmos da tarefa 1, em `/data/predicao-custo/custos/` na sumatra. **A base não deve ser
alterada.**

> **Atenção: os dados vão de janeiro/2015 a junho/2025. Eles acabam no MEIO de 2025.**
> 2025 nunca entra no treino nem na escolha dos hiperparâmetros; os 6 meses de 2025 servem só para
> o **teste extra**.

| arquivo | para quê |
|---|---|
| `series/mensal/` | o custo de cada paciente em cada mês: a série da tarefa 1, para conferir a soma dos grupos e para a coorte |
| `procedimentos/` | **cada item cobrado**, com o `custo` e o grupo (`categoria`): daqui sai o custo de cada grupo por paciente e mês |
| `pacientes.parquet` | a coorte, o câncer e o início das séries (como na tarefa 1), e as variáveis **sexo** (`sexo`), **data de nascimento** (`data_nascimento`), **tipo de câncer** (`cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`) e **data do diagnóstico** (`sentinela_data`) |
| `detalhes/comorbidades/` | uma linha por comorbidade registrada do paciente: `id_pessoa`, `data` (quando foi registrada), `comorbidade` (o nome, por exemplo "Hipertensão não complicada") e `classificacao` |

- **O custo de cada grupo** é a soma do `custo` dos itens do grupo, por paciente e mês (tutorial da
  tarefa 2, seção 1). **Os 8 grupos somados dão exatamente o custo da tarefa 1**: confiram.
- **Os itens sem valor contam 0**, como na tarefa 1. A taxa e o medicamento da quimioterapia e a
  diária da internação quase sempre vêm **sem valor**. Não imputem valor.
- **Os grupos são fixos, iguais para todos** (as 8 categorias que a base já traz, coluna
  `categoria`):

| grupo | o que entra |
|---|---|
| consultas ambulatoriais | consultas de todas as especialidades, fisioterapia, psicologia, urgência |
| exames laboratoriais | anatomopatológico, biópsia, hemograma, PSA, marcador tumoral, função renal e hepática, hemoterapia e os outros exames de laboratório |
| exames de imagem | tomografia, ressonância, ultrassom, colonoscopia, endoscopia, raio-x, mamografia, broncoscopia |
| procedimentos oncologicos | quimioterapia, radioterapia, medicina nuclear (PET, cintilografia) |
| internacao | visita hospitalar, intensivista, UTI, diária |
| cirurgias | os honorários de cirurgia e procedimentos (prostatectomia, colectomia, lobectomia...) |
| outros exames | exame cardíaco (ECG, Holter, ergométrico), função pulmonar, ecocardiograma |
| servicos complementares | os itens que nenhuma regra classifica: material, medicamento, taxa, diária, gabarito, serviço complementar |

- **As comorbidades vêm de `detalhes/comorbidades/`, filtradas pela data de corte.** As colunas
  `n_comorbidades` e `comorbidades` do `pacientes.parquet` **não servem**: elas juntam todas as
  datas, inclusive depois do corte, e isso é vazamento.
- **Nada além do custo, da data e das variáveis do paciente entra no modelo.**

---

## Desenho

### O que é igual à tarefa 1

Leiam de novo, na tarefa 1, as seções abaixo. **Tudo vale, só com o `sentinela`:**

- **"O que é a data de corte"**;
- **"Quem entra: a coorte"**: os mesmos critérios (um dos 3 cânceres; diagnóstico até o corte;
  continua no plano até jun/2025; **pelo menos 24 meses desde o diagnóstico** na data de corte). **A
  coorte de cada corte é a mesma do `sentinela` da tarefa 1**, o que permite comparar as tarefas nos
  mesmos pacientes;
- **"Quais datas"**: os mesmos cortes de teste (31/12/2023, 31/12/2021, 31/12/2019 e o teste extra
  em 31/12/2024) e de validação (2020, 2021 e 2022 para 1 ano; 2018 para 3 anos); 5 anos usa os
  hiperparâmetros dos 3 anos; o teste extra usa os do 1 ano; paciente sem as datas cheias para a
  validação do seu horizonte usa os mesmos hiperparâmetros da validação de 1 ano;
- **"Divisão em treino, validação e teste"**: a sequência (validação → escolha → treino final →
  teste uma única vez);
- **a previsão**: os mesmos modelos e o mesmo código de séries temporais (sktime, as árvores como
  previsor global recursivo, os fundacionais), no mesmo formato padrão.

### Parte 1: uma série por câncer × grupo

Em cada data de corte, somem o custo de cada grupo **nos pacientes da coorte daquele corte**, mês a
mês, desde o diagnóstico de cada um. São 24 séries (3 cânceres × 8 grupos). Quem tem 2 cânceres
entra nos 2, como na tarefa 1. Exemplo **ilustrativo** (não são valores reais), corte em 31/12/2023:

| série | ... | nov/2023 | dez/2023 | jan/2024 (prever) | ... | dez/2024 (prever) |
|---|---|---|---|---|---|---|
| `pulmao\|internacao` | ... | 182.300 | 95.400 | ? | ... | ? |
| `pulmao\|consultas ambulatoriais` | ... | 61.200 | 58.900 | ? | ... | ? |
| ... (24 séries) | | | | | | |

- O modelo prevê o custo de cada série nos meses depois do corte, e o erro é medido na própria
  série: o custo do grupo no câncer, no horizonte.
- **Por que só a coorte:** o real é o custo dos mesmos pacientes da tarefa 1. Como todos da coorte têm
  pelo menos 24 meses desde o diagnóstico, **nos 24 meses antes do corte ninguém entra nem sai** da
  soma: a parte recente da série é sempre dos mesmos pacientes. Antes disso a série cresce, porque
  os pacientes vão sendo diagnosticados.
- As séries da parte 1 não têm variáveis do paciente: são a soma de muitos pacientes.

### Parte 2: uma série por paciente × grupo

Cada paciente da tarefa 1 vira **8 séries**, uma por grupo, com o custo dele naquele grupo em cada mês
(0 nos meses sem item do grupo). Exemplo **ilustrativo**, um paciente, corte em 31/12/2023:

| série | ... | nov/2023 | dez/2023 | jan/2024 (prever) | ... |
|---|---|---|---|---|---|
| `123456\|consultas ambulatoriais` | ... | 180,00 | 0,00 | ? | ... |
| `123456\|procedimentos oncologicos` | ... | 2.100,00 | 1.950,00 | ? | ... |
| `123456\|internacao` | ... | 0,00 | 0,00 | ? | ... |
| ... (8 séries) | | | | | |
| **soma = a série da tarefa 1** | ... | 2.280,00 + ... | 1.950,00 + ... | **custo previsto do paciente** | ... |

- O modelo prevê as 8 séries de cada paciente; **o custo previsto do paciente é a soma dos 8
  grupos**. O custo dele em cada ano e no horizonte inteiro (a resposta da PP1), o de cada câncer e o
  total são a soma dos meses, como na tarefa 1 (bottom-up).
- **Séries sem nenhum custo até o corte** (por exemplo, quem nunca teve cirurgia): os modelos de uma
  série por vez (AutoETS, AutoARIMA, Prophet) não rodam nelas e a previsão é 0. Os modelos globais e
  os fundacionais preveem todas (tutorial 2, seção 5).
- São **até 8 vezes mais séries** que na tarefa 1: os modelos demoram mais.

### As variáveis do paciente (parte 2)

| variável | coluna(s) no modelo | de onde vem | muda com o mês previsto? |
|---|---|---|---|
| **grupo da série** | `grupo_<grupo>` (0/1) | o id da série | não |
| **sexo** | `sexo` (M = 1, F = 0; `I`, indeterminado, ~1% da base, fica vazio) | `pacientes.parquet`, `sexo` | não |
| **tipo de câncer** | `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal` (0/1; o paciente pode ter mais de um) | `pacientes.parquet` | não |
| **idade** | `idade`: a idade, em anos, **no mês previsto** | `pacientes.parquet`, `data_nascimento` | sim |
| **meses desde o diagnóstico** | `meses_desde_diagnostico`: os meses do diagnóstico até o **mês previsto** (já era variável na tarefa 1) | o início da série (a sentinela) | sim |
| **comorbidades até o corte** | `n_comorbidades` (quantas comorbidades **diferentes** registradas até o corte) e uma coluna 0/1 para cada uma das **10 mais frequentes** no treino (`comorb_...`) | `detalhes/comorbidades/`, só as registradas até o corte | não |

**Onde entram:**

| modelos | variáveis |
|---|---|
| **árvores e TabPFN** | todas: o grupo da série, sexo, tipo de câncer, idade, meses desde o diagnóstico e comorbidades |
| **TimesFM e Timestral** | o grupo da série, sexo, tipo de câncer, idade e meses desde o diagnóstico, como covariáveis **conhecidas também nos meses previstos**. **Sem as comorbidades** |
| **AutoETS, AutoARIMA, Prophet** | nenhuma: só a série, como na tarefa 1 |

- **TimesFM e Timestral** veem as séries de muitos pacientes juntas (em lotes). Por isso conseguem
  usar até as variáveis que não mudam dentro de uma série (sexo, câncer, grupo), comparando os
  pacientes.
- **AutoETS, AutoARIMA e Prophet** ajustam uma série de cada vez:
  - o sexo, o câncer e o grupo são constantes dentro da série, e o modelo não os separa do nível
    dela;
  - a idade e os meses desde o diagnóstico crescem 1 mês a cada mês: são uma tendência em linha
    reta, e iguais entre si.

**Nenhuma é vazamento:**

- o grupo, o sexo e o câncer não mudam;
- a idade e os meses desde o diagnóstico mudam, mas o valor deles em qualquer mês futuro **já é
  conhecido** na data de corte (pela data de nascimento e pela data do diagnóstico). Por isso entram
  **no mês previsto**;
- as comorbidades entram **como estavam na data de corte**. O modelo não precisa saber as
  comorbidades do futuro.

### As comorbidades: o que se sabia até o corte

**A data da comorbidade só serve para filtrar; o modelo não vê a data.** Em cada data de corte, o
paciente recebe **todas as comorbidades registradas até aquele dia**. Exemplo (ilustrativo): um
paciente com hipertensão registrada em mar/2016, diabetes em ago/2019 e insuficiência renal em
mai/2022:

| corte | `n_comorbidades` | `comorb_hipertensao...` | `comorb_diabetes...` | `comorb_insuficiencia_renal` |
|---|---|---|---|---|
| 31/12/2018 | 1 | 1 | 0 | 0 |
| 31/12/2020 | 2 | 1 | 1 | 0 |
| 31/12/2023 | 3 | 1 | 1 | 1 |

- **Dentro de um corte**, os valores são os mesmos em todos os meses da série: é o que se sabia
  naquele dia.
- **De um corte para o outro**, a lista só cresce. No corte de 2018, a diabetes de 2019 **não
  aparece**.
- **As 10 comorbidades das colunas 0/1** são as que têm mais pacientes no treino daquele corte,
  registradas até o corte (tutorial 2, seção 3). A regra é fixa; não escolham à mão.
  `n_comorbidades` conta todas, inclusive as que não estão entre as 10.
- Há registros com data **depois do fim da base** (jun/2025) e antes de 2015. O filtro pela data de
  corte resolve: os de depois do corte não entram, e os de antes de 2015 entram.

---

## Modelos

**Os mesmos da tarefa 1, com a mesma divisão, nas duas partes:**

| Aluno(a) | Série temporal | Fundacional | Árvore |
|---|---|---|---|
| Gabi | **Prophet** | **TimesFM 2.5** | **LightGBM** |
| Gabriel | **AutoARIMA** | **TabPFN** | **XGBoost** |
| Leandro | **AutoETS** | **Timestral** (Mistral) | **CatBoost** |
| **Todos** | **Baselines:** média dos últimos 12 meses e último ano repetido | | |

- **O código é o da tarefa 1** (tutorial 1, seção 5), com as séries de cada parte no lugar
  das séries dos pacientes (tutorial 2, seções 4 e 5).
- **Árvores e TabPFN:** a versão rápida do previsor global da tarefa 1 (recursiva, um modelo para
  todas as séries). Na parte 2, com as variáveis do paciente e o grupo da série (tutorial 2,
  seção 5). Perda Tweedie nas árvores, como na tarefa 1.
- **TimesFM e Timestral:** os mesmos da tarefa 1. Na parte 2, com o grupo, o sexo, o câncer, a idade
  e os meses desde o diagnóstico como covariáveis (TimesFM: XReg; Timestral: `known_covariates`),
  sem as comorbidades (tutorial 2, seção 5).
- **Baselines:** na parte 1, rodem nas 24 séries. Na parte 2, **não precisam rodar**: a média dos
  últimos 12 meses e o último ano repetido de cada grupo, somados, dão exatamente as baselines
  `sentinela` da tarefa 1.
- **Hiperparâmetros:** a **mesma grade** da tarefa 1 (seção "Hiperparâmetros: Grid Search, com a
  mesma grade para todos"), só Grid Search, `SEED = 42`. **Cada parte escolhe os seus**:
  - parte 1: o menor MAE do custo total de cada série câncer × grupo no horizonte;
  - parte 2: o menor MAE do custo total do **paciente** no horizonte (a soma dos grupos), como na
    tarefa 1.
- **GPU e tempo:** a parte 2 tem até 8 vezes mais séries. Testem antes com uma amostra de pacientes
  para estimar o tempo e, se algum modelo precisar de GPU (TimesFM, TabPFN e Timestral ficam muito
  mais rápidos com ela) ou demorar demais, **avisem antes de rodar**: criamos uma máquina no RunPod.
- **Nenhum modelo vale a pena se não vencer as baselines.**

---

## Passo a passo

**Sigam estes passos na ordem.** Cada passo diz o que fazer, como fazer, o que salvar e quando ele
está pronto. O código está em **dois tutoriais**:

- [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_2.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_2.md), o
  **tutorial 2**: o custo por grupo, as séries das duas partes, as variáveis do paciente, as
  previsões, a validação, as métricas e a explicação das variáveis;
- [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md), o **tutorial 1**: o preparo (coorte,
  painel), as métricas e os modelos, que esta tarefa reaproveita sem mudança. A seção 0 do tutorial
  da tarefa 2 diz exatamente o que rodar dele antes.

Não há biblioteca nova além das da tarefa 1 (o SHAP já está no ambiente).

### Passo 1 — Montar o custo por grupo e as séries das duas partes

- Rodem a seção 0 do tutorial 2 (o preparo da tarefa 1, só `sentinela`).
- Somem o custo de cada grupo por paciente e mês (seção 1) e **confiram** que os 8 grupos somam o
  custo da tarefa 1 (a diferença deve ser ~0).
- Montem as séries da parte 2 (paciente × grupo) e as da parte 1 (câncer × grupo) no corte
  31/12/2023 (seção 2).

**Pronto quando:** a conferência dá ~0; conseguem mostrar, para um paciente, as 8 séries desde o
diagnóstico e que a soma delas é a série dele na tarefa 1; as 24 séries da parte 1 existem.

### Passo 2 — Análise descritiva das séries

**A mesma análise descritiva do passo 2 da tarefa 1**, com o mesmo procedimento, agora **nas séries
desta tarefa** e **só no `sentinela`** (as séries começam no diagnóstico). Façam as 7 figuras da
tarefa 1 **duas vezes**:

- **parte 1:** nas 24 séries câncer × grupo;
- **parte 2:** nas séries paciente × grupo (uma figura por grupo, ou os 8 grupos lado a lado).

Antes de qualquer modelo, conheçam as séries. Façam e guardem as figuras de:

1. % de meses com custo por série (quantos meses são zero);
2. distribuição do custo mensal e do custo anual por série (histograma, em escala log);
3. sazonalidade: custo médio por mês do ano;
4. **custo médio por mês depois do diagnóstico** (de 0 a +60 meses da sentinela), por câncer;
5. tamanho das séries (meses de histórico) no `sentinela`, marcando o mínimo de 24 meses;
6. quantos pacientes com câncer ficam fora da coorte, por câncer: os que saíram do plano antes de
   jun/2025 e os que têm menos de 24 meses de série desde o diagnóstico;
7. custo total por mês de 2015 a 2024, por câncer, marcando 2020–2021 (COVID).

As figuras 5 e 6 usam o corte 31/12/2023, como na tarefa 1. Na parte 2, as 8 séries de um paciente
têm o tamanho da série dele, e a coorte é a mesma do `sentinela` da tarefa 1: as figuras 5 e 6 repetem
os números da tarefa 1 (só o `sentinela`).

Na parte 2, que também usa as variáveis do paciente, façam mais uma figura:

8. **variáveis do paciente:** % de pacientes com pelo menos uma comorbidade registrada até o corte,
   as 15 mais frequentes, o custo em 2024 × nº de comorbidades (0, 1, 2, 3 ou mais), e o custo em 2024
   por sexo, faixa de idade (até 59, 60–69, 70–79, 80 ou mais) e meses desde o diagnóstico (24–35,
   36–59 e 60 ou mais), por câncer.

**Pronto quando:** as 7 figuras das duas partes e a figura 8 estão salvas, cada uma com 1 ou 2 frases
do que mostram (vão para o documento de resultados).

### Passo 3 — As variáveis do paciente de cada data de corte

Com o código da seção 3 do tutorial 2, para **cada data de corte** (as de teste e as de
validação):

1. `static_at(...)`: as 10 comorbidades do treino daquele corte e as variáveis de cada série
   paciente × grupo;
2. anotem, para cada corte: nº de pacientes e de séries no treino e na coorte, a lista das 10
   comorbidades, a % de pacientes com cada uma e o nº de pacientes sem sexo ou sem data de nascimento
   (vão para o documento de resultados).

**Pronto quando:**

- os pacientes da coorte em cada corte são **os mesmos** do `sentinela` da tarefa 1;
- **nenhuma comorbidade registrada depois do corte** entra (confiram a maior data usada);
- as variáveis do paciente são iguais nas 8 séries dele, e só o `grupo_...` muda.

### Passo 4 — Baselines

- **Parte 1:** rodem as duas baselines da tarefa 1 nas 24 séries (seção 4 do tutorial 2) e
  salvem como os outros modelos (passo 6).
- **Parte 2:** usem as linhas `sentinela` de `metricas_baselines.csv` da tarefa 1 (a soma das
  baselines de cada grupo dá exatamente a da tarefa 1).

**Pronto quando:** as baselines das duas partes estão prontas para comparar.

### Passo 5 — Escolher os hiperparâmetros na validação

Igual ao passo 5 da tarefa 1, com o código da seção 6 do tutorial 2, **para cada parte**:

1. **Grid Search** com a mesma grade da tarefa 1, sem mudar os valores;
2. para cada combinação, em cada corte de validação: montem as séries daquele corte, treinem só com
   o que se sabe até ele, prevejam e meçam o erro (parte 1: o custo total de cada série câncer ×
   grupo; parte 2: o custo total do paciente) no horizonte;
3. tirem a **média** dos cortes de validação;
4. escolham a combinação com o **menor MAE**; o erro do montante desempata.

**Salvar:** `hiperparametros_<modelo>_grupo.csv` (parte 1) e
`hiperparametros_<modelo>_paciente_grupo.csv` (parte 2), com **todas** as combinações testadas.

**Pronto quando:** cada modelo tem a combinação escolhida para cada horizonte, nas duas partes.

### Passo 6 — Treino final e previsão do teste

Igual ao passo 6 da tarefa 1, com o código das seções 4 e 5 do tutorial 2, **para cada
parte**:

1. com a combinação escolhida, treinem **de novo com tudo até a data de corte do teste**;
2. prevejam o horizonte **uma única vez**;
3. salvem (o tutorial já separa o id da série em duas colunas):
   - parte 1: `previsoes_<modelo>_sentinela_<horizonte>_grupo.parquet` (`cancer`, `grupo`, `mes`,
     `previsto`...);
   - parte 2: `previsoes_<modelo>_sentinela_<horizonte>_paciente_grupo.parquet` (`id_pessoa`,
     `grupo`, `mes`, `previsto`...);
4. **teste extra:** com os hiperparâmetros do 1 ano, treino até 31/12/2024, previsão de jan a
   jun/2025.

**Não voltem ao passo 5 depois de ver o teste.**

**Pronto quando:** existem as previsões de teste de cada modelo e horizonte nas duas partes (por
modelo, 4 testes × 2 partes = 8 arquivos).

### Passo 7 — Calcular as métricas

Com o código da seção 7 do tutorial 2 e das seções 4.7 e 4.8 do tutorial 1:

1. **Parte 1:** o custo total de cada série câncer × grupo no horizonte: MAE, WAPE e erro do
   montante nas 24 séries, o erro do montante de cada série e o erro por ano do horizonte;
2. **Parte 2:** somem os 8 grupos de cada paciente (`to_patient`) e calculem **as mesmas métricas da
   tarefa 1** (passo 7 dela): no total e por câncer, por tempo desde o diagnóstico (24–35, 36–59 e 60
   meses ou mais) e por ano do horizonte. Além delas, o erro do custo total do paciente **em cada
   grupo**;
3. **parte 1 × parte 2:** o montante de cada câncer × grupo previsto direto (parte 1) e somando os
   pacientes (parte 2), contra o real;
4. **tarefa 1 × parte 2:** para o mesmo modelo, horizonte e recorte, o erro do custo do paciente nas
   duas (só o `sentinela` da tarefa 1).

**Salvar:** `metricas_<modelo>_grupo.csv` (parte 1) e `metricas_<modelo>_paciente_grupo.csv` (parte
2, com as mesmas colunas da tarefa 1).

**Pronto quando:** dá para comparar, na mesma tabela, os seus modelos nas duas partes, na tarefa 1 e
as baselines.

### Passo 8 — Gráficos

Façam estes gráficos, para os seus modelos e as baselines:

1. **Parte 1:** as 24 séries câncer × grupo, com o histórico, o real e o previsto (como a seção 4.9
   do tutorial 1, uma linha por série);
2. **Parte 1 × parte 2:** o custo de cada câncer × grupo no horizonte: real, previsto direto e
   previsto somando os pacientes (barras);
3. **Resposta da PP1 (parte 2):** custo projetado × real por paciente em 1, 3 e 5 anos, por câncer;
4. **Erro por ano do horizonte** (ano 1 a 5), nas duas partes;
5. **Tarefa 1 × parte 2:** erro do custo total do paciente em 1, 3 e 5 anos, por modelo;
6. **3 a 5 pacientes de exemplo:** custo mensal real e previsto de cada grupo e da soma, com a
   previsão da tarefa 1 junto.

**Pronto quando:** os 6 gráficos estão salvos, com título, eixos em R$ e legenda.

### Passo 9 — Quais variáveis explicam o custo

Com o código da seção 8 do tutorial 2, **para cada modelo** da parte 2 e em cada
horizonte, no **teste** (com o modelo já escolhido; nada é treinado de novo):

1. **Importância por permutação, por grupo de variáveis** (árvores e TabPFN): quanto o MAE do custo
   total do paciente piora quando cada variável é embaralhada entre os pacientes. Os grupos são: sexo,
   idade, tipo de câncer e comorbidades;
2. **SHAP** (árvores, `shap.TreeExplainer`): o gráfico de resumo (`summary_plot`) com todas as
   colunas, a soma por grupo de variáveis (inclusive o custo até o corte, os meses desde o diagnóstico
   e o grupo da série) e a mesma soma separada por grupo de procedimento;
3. **Retirar um grupo** (TimesFM e Timestral): quanto o erro piora quando as covariáveis de cada
   grupo saem.

**Salvar:** `permutacao_<modelo>_<horizonte>.csv` e as figuras do SHAP.

**Respondam por escrito, cada resposta apoiada numa tabela ou num gráfico:**

- quais grupos de variáveis **mais pesam** na previsão? A ordem é a mesma nos vários modelos e
  horizontes?
- além do custo até o corte, alguma variável do paciente pesa de verdade (aumento do MAE bem acima de
  zero)?
- **para que lado** cada variável empurra o custo previsto (SHAP)? Por exemplo: mais meses desde o
  diagnóstico diminuem o custo? Ter mais comorbidades aumenta? Os pacientes mais velhos custam mais?
- o que pesa **muda de um grupo de procedimento para outro** (por exemplo, as comorbidades na
  internação × nas consultas)?
- **quais comorbidades** mais pesam?

**Pronto quando:** existem as tabelas de permutação, as figuras do SHAP e as respostas escritas.

### Passo 10 — Interpretar os resultados

Os mesmos itens do passo 9 da tarefa 1 (sem a comparação entre cenários), e mais. Respondam por
escrito:

1. **quais grupos são previsíveis** (parte 1) e quais não são? Os grupos de valor alto e poucos meses
   (internação, cirurgias) erram mais?
2. **prever por grupo e somar melhorou a previsão do custo do paciente** em relação à tarefa 1? Em
   qual horizonte e para quem (câncer, tempo desde o diagnóstico)?
3. **para o montante de cada grupo**, prever direto (parte 1) ou somar os pacientes (parte 2): qual
   erra menos?

**Pronto quando:** as respostas estão escritas, cada uma apoiada numa tabela ou num gráfico.

### Passo 11 — Documento com os resultados

Escrevam o documento com os resultados, como na seção "O que entregar".

---

## Métricas

Sempre em R$, só no `sentinela`:

| parte | nível | métricas |
|---|---|---|
| **parte 1** | série câncer × grupo: custo total no horizonte | MAE, WAPE e erro do montante (%) nas 24 séries; erro do montante de cada série |
| parte 1 | série câncer × grupo × ano do horizonte | MAE, WAPE |
| **parte 2** | paciente: custo total no horizonte (a soma dos grupos; a resposta da PP1) | **as mesmas da tarefa 1**: MAE, RMSE, R², WAPE, no total e por câncer, por tempo desde o diagnóstico |
| parte 2 | paciente × ano do horizonte | MAE, WAPE |
| parte 2 | paciente × grupo: custo total no horizonte | MAE, WAPE, erro do montante, por grupo |
| **parte 1 × parte 2** | câncer × grupo: montante no horizonte | erro do montante (%) das duas |

- **WAPE** = Σ|erro| / Σ real. **Erro do montante** = (Σ previsto − Σ real) / Σ real.
- **Tarefa 1 × parte 2** usa sempre a mesma coorte, horizonte e modelo: a diferença no erro vem de
  prever por grupo e, nas árvores, no TabPFN, no TimesFM e no Timestral, também das variáveis do
  paciente.

## O que entregar

Basta um documento com os resultados:

- **Introdução e objetivo:** a PP1, os resultados da tarefa 1 (que motivaram esta tarefa) e as
  perguntas desta etapa: os grupos são previsíveis? Prever por grupo melhora a previsão do paciente?
  Prever o grupo direto ou somar os pacientes? Quais variáveis mais explicam o custo?
- **Dados:** o cenário `sentinela`, a coorte de cada horizonte, os 8 grupos (e quanto cada um pesa no
  custo), as séries de cada parte, as variáveis do paciente (de onde vêm e por que não são vazamento),
  as 10 comorbidades de cada corte e a análise descritiva.
- **Metodologia:** as duas partes, os modelos, a validação, os hiperparâmetros escolhidos na grade em
  cada parte, a regra das séries sem custo e os métodos de explicação (permutação, SHAP e retirada de
  grupos).
- **Resultados:** as métricas das duas partes (com as comparações parte 1 × parte 2 e tarefa 1 ×
  parte 2), os gráficos do passo 8 e a explicação das variáveis do passo 9, sempre comparados com as
  baselines.
- **Discussão:** a resposta à PP1 com a previsão por grupo, quais grupos são previsíveis, quais
  variáveis mais pesam e em que direção, e as limitações:
  - o custo é só o dos itens com valor (o medicamento da quimioterapia e a diária da internação quase
    sempre vêm sem valor, então o custo de procedimentos oncológicos e de internação fica abaixo do
    real);
  - grupos de valor alto e poucos meses (internação, cirurgias) têm séries quase sempre zeradas;
  - as comorbidades valem como estavam no corte; uma comorbidade registrada depois não entra, e a data
    do registro pode ser posterior ao início da doença;
  - a previsão vale para quem continua no plano e tem pelo menos 24 meses desde o diagnóstico;
  - COVID; inflação.
