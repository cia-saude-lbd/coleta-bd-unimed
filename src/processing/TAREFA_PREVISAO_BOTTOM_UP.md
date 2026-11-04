# Tarefa de iniciação científica: GP_Custos_SERIH — previsão do custo mensal de pacientes oncológicos com séries temporais (histórico do plano × histórico desde o diagnóstico)

*Versão — novembro/2026*

**Pergunta de pesquisa (PP1):** *Dado o diagnóstico de câncer de pulmão, próstata e colorretal,
qual é o custo total projetado para o paciente no próximo ano e em horizontes mais longos (3 a 5
anos)?*

**Objetivo geral:** responder à PP1 prevendo o **custo mensal de cada paciente oncológico** usando
**só o custo e a data**: a série temporal de custo por mês do paciente. Os horizontes são **1 ano**
(o próximo ano), **3 anos** e **5 anos**. A previsão é **bottom-up**: o modelo prevê o custo de cada
paciente em cada mês, e os meses são somados para dar o custo do paciente em cada ano e no horizonte
inteiro (o **custo total projetado** da PP1), o montante de cada câncer e o total.

A pergunta central é **como os modelos lidam com o histórico**. Cada modelo é rodado em **dois
cenários**:

- **`plano`:** o modelo é treinado com **todos os dados do paciente**: a série começa quando ele
  entrou no plano (ou em jan/2015, início dos dados). É um histórico longo, com os anos antes do
  câncer.
- **`sentinela`:** o modelo é treinado **a partir do diagnóstico**: a série começa no mês da
  sentinela, onde aparece o primeiro vestígio de que o paciente tem câncer. Os meses antes dela são
  descartados. É um histórico curto, só a fase do câncer.

Compararemos o **Prophet**, as baselines do **sktime** e modelos de árvores (XGBoost, LightGBM,
CatBoost, Extra Trees) usados como previsores de séries temporais, nos dois cenários. Os modelos
desta etapa entram no hub de modelos do **GP_Custos_SERIH**. As previsões serão mostradas na
interface de custo, que já mostra o custo de cada paciente por mês e o custo de cada câncer ao longo
do tempo.

---

## O que muda em relação à tarefa anterior

| | Tarefa anterior (regressão) | Esta tarefa (séries temporais) |
|---|---|---|
| Base | `View_Executante_Comorb_20k_tratado_adriano_TabICL.parquet` | processamento de custo em `/data/predicao-custo/custos/` |
| Unidade | 1 linha por paciente | 1 série mensal por paciente (paciente × mês) |
| Alvo | custo total do paciente no período inteiro | custo **mensal**, somado no **próximo ano**, em **3 anos** e em **5 anos** |
| Variáveis | atributos do paciente | **só o custo e a data** (meses anteriores, mês do ano, meses desde o início da série) |
| Histórico | — | dois cenários: desde a entrada no **plano** × desde a **sentinela** |
| Divisão | aleatória 80/20, `random_state=42` | **temporal**: tudo antes da data de corte é treino, tudo depois é teste |
| Validação | K-fold (10 folds) | **backtesting**: várias datas de corte no passado |
| Modelos | ensembles de árvores sobre variáveis tabulares | Prophet (1 por paciente), baselines do sktime e árvores como previsores globais (1 modelo para todos) |
| Métricas | MAE, MSE, RMSE, R², MAPE | as mesmas + **WAPE** e **erro do montante**, em vários níveis (paciente-mês, paciente-ano, câncer, total) |

**Por que mudar:** a tarefa anterior previu o custo total do paciente sem a série no tempo, e não
deu bons resultados. Esta tarefa olha o custo de cada paciente **mês a mês**.

O que **continua igual**: rigor metodológico, reprodutibilidade (`SEED = 42`), mesma divisão para
todos, registro de todas as combinações de hiperparâmetros, interpretação (SHAP para as árvores),
recorte por tipo de câncer e por faixa de custo, e relatório seguindo **TRIPOD-AI** e **PROBAST-AI**.

---

## Base de dados

**Local (sumatra):** `/data/predicao-custo/custos/`. É o resultado do processamento de custo deste
repositório. Ele lê a view **requisitante** (as cobranças), de 2015 a 2025 (as competências exatas
estão em `manifesto.json`).

| arquivo | o que é | uso na tarefa |
|---|---|---|
| `series/mensal/` | custo de cada paciente **por mês** (só os meses com procedimento) | **a série a prever** |
| `series/anual/` | a soma exata do mensal por ano | conferir o "real" |
| `series/por_cancer_mensal.parquet` | custo de todos os pacientes de cada câncer por mês | conferir o fim da base (atraso de faturamento) |
| `pacientes.parquet` | 1 linha por paciente: câncer, sentinela, entrada/saída do plano... | **só** para a coorte e o início das séries |
| `procedimentos/` | cada item cobrado | não entra no modelo; serve para entender o custo de um paciente |

**Como ler, montar as séries e evitar vazamento:** está tudo no
[TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), seções 2 e 4. **Leia antes de começar.** O código
desta tarefa usa as funções de lá (`cohort_at`, `STARTS`, `monthly_panel`, `metrics`...).

### Pontos que precisam ser entendidos antes de modelar

- **Alvo = `custo` (custo total do mês).** Não use `custo_oncologico`: ele é só uma parte do custo.
- **Só o custo e a data.** Nenhuma outra variável entra no modelo: nem idade, nem sexo, nem
  procedimentos, nem as colunas de resumo de `pacientes.parquet`.
- **Muitos meses valem 0.** Só existem os meses com procedimento; os outros são completados com 0
  (`monthly_panel` do tutorial). A série é intermitente e assimétrica (poucos meses muito caros).
- **Custo conhecido.** Material, medicamento, taxa, diária e gabarito vêm **sem valor** na view
  (só ~41% das cobranças têm valor). O `custo` é o custo dos itens com valor, sobretudo honorários e
  serviços complementares. Nesta etapa **não imputem** os itens sem valor: documentem a limitação.
- **Tipo de câncer:** colunas `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`. Um paciente
  pode ter mais de um. Na análise por câncer, ele entra em cada um, como na interface.
- **Sentinela** (`sentinela_data`): a data tratada como o diagnóstico, que é o mais cedo entre o 1º
  CID de câncer e o 1º evento oncológico.
- **Ninguém altera os arquivos.** Toda transformação é feita em código, de forma reprodutível. Os
  dados não saem da sumatra.

---

## Desenho do problema

### Coorte

Na data de corte, entram os pacientes com um dos 3 cânceres que **já foram diagnosticados**
(`sentinela_data <= corte`) e que **ainda estavam no plano** (`data_exclusao` vazia ou depois do
corte). Quem sai do plano **depois** do corte continua na coorte, porque no momento da previsão não
se sabe quem vai sair. Reportem esses pacientes à parte. **A coorte é a mesma nos dois cenários.**

### Os dois cenários de histórico

| cenário | a série começa em | até |
|---|---|---|
| `plano` | o mais cedo entre a entrada no plano (`data_inclusao`, limitada a jan/2015), o 1º procedimento e a sentinela | o corte |
| `sentinela` | o mês da sentinela | o corte |

- O período a prever e o "real" são **os mesmos** nos dois cenários. Muda só o que o modelo vê.
- No `sentinela`, quem foi diagnosticado perto do corte tem **poucos meses** de série (às vezes 1).
  Cada modelo precisa de uma regra para séries curtas, declarada no relatório (ver Prophet e
  baselines abaixo).
- Perguntas a responder:
  - Qual cenário prevê melhor, no total e por câncer?
  - Os anos antes do câncer **ajudam** (mais dados) ou **atrapalham** (o custo muda de patamar no
    diagnóstico)?
  - Como cada modelo se sai em quem tem pouco histórico desde o diagnóstico (1–3, 4–6, 7–12, 13–24,
    25+ meses)?

### Data de corte e horizontes

- **Corte:** o último dia que o modelo pode ver, sempre **31 de dezembro**. Nada depois dele entra no
  treino nem nas variáveis. Assim, o "ano 1" do horizonte é o ano civil seguinte ao corte.
- **H12 (próximo ano):** os 12 meses seguintes ao corte.
- **H36 (3 anos):** os 36 meses seguintes.
- **H60 (5 anos):** os 60 meses seguintes.
- A previsão é sempre **mês a mês** até o fim do horizonte; o custo de cada ano e o total do
  horizonte são somas.

### Bottom-up

```
previsão mensal ──soma──▶ paciente × ano do horizonte (1..5) ──soma──▶ paciente: total em 1, 3 ou 5 anos (PP1)
       │                              │                                        │
       └───────────────────── soma por câncer ─────────────────────────────────┴──▶ montante por câncer e total
```

Todos os modelos **preveem o mês**. O ano e o horizonte são sempre a **soma** das previsões mensais,
nunca um modelo separado.

### Datas combinadas (iguais para todos)

A base vai de 2015 a 2025. O alvo de validação de cada horizonte termina **até** o corte de teste,
para que o teste não influencie a escolha dos hiperparâmetros.

| horizonte | validação: corte(s) → prevê | **teste: corte → prevê** |
|---|---|---|
| **H12** | 31/12/2021 → 2022; 31/12/2022 → 2023; 31/12/2023 → 2024 (3 cortes) | **31/12/2024 → 2025** |
| **H36** | 31/12/2019 → 2020 a 2022 | **31/12/2022 → 2023 a 2025** |
| **H60** | — (ver abaixo) | **31/12/2020 → 2021 a 2025** |

- **H60 não tem validação própria:** um corte de validação teria que ser 31/12/2015 (prevendo 2016
  a 2020), com só 1 ano de histórico. Usem os hiperparâmetros escolhidos na validação do H36 e
  declarem isso. Quem quiser pode reportar o corte de 2015 como análise complementar.
- **O teste é usado uma vez só**, na avaliação final de cada horizonte.
- **Antes de tudo, confiram o fim da base.** Os últimos meses podem estar incompletos, porque as
  contas chegam com atraso (seção 4.1 do tutorial). Se 2025 estiver incompleto, recuem **todas** as
  datas um ano. A decisão é tomada **uma vez, em conjunto**, e vale para todos.
- Tudo o que tem aleatoriedade usa `SEED = 42`.

### Cuidados nos horizontes longos (3 e 5 anos)

- **Saída do plano e óbito:** muitos pacientes não chegam ao fim de 3 ou 5 anos no plano. O custo
  zero depois da saída é real para a operadora, mas nenhum modelo baseado só no custo sabe quem vai
  sair. Reportem as métricas para **todos** e, à parte, para quem **ficou no plano o horizonte
  inteiro**, e mostrem o % de saídas por ano do horizonte e por câncer.
- **COVID-19:** 2020 e 2021 estão dentro das janelas do H36 (validação) e do H60 (teste). Na AED,
  vejam a queda de custo nesses anos e discutam o efeito nos resultados.
- **Inflação e reajustes:** os valores são nominais (R$ de cada ano). Em 5 anos os preços mudam, e
  modelos de árvores não extrapolam tendência. Documentem a limitação (corrigir por um índice, ex.:
  IPCA, é extensão opcional e deve ser declarada).
- **Erro acumulado:** na previsão recursiva, cada mês previsto vira histórico do seguinte. Em 60
  passos, o erro se acumula; por isso as métricas são reportadas **por ano do horizonte** (1 a 5).
- **Coortes diferentes por horizonte:** cada corte tem a sua coorte (diagnosticados até ele). O H60
  vê pacientes diagnosticados até 2020; o H12, até 2024. Reportem o tamanho de cada coorte.

---

## Divisão de modelos entre os alunos (sugestão; ajustem entre vocês)

Cada modelo é rodado **nos dois cenários** (`plano` e `sentinela`), com a mesma busca de
hiperparâmetros em cada um.

| Aluno(a) | Modelo(s) | Hiperparâmetros mínimos a explorar |
|---|---|---|
| Gabi | **Prophet** (1 por paciente) | `growth` (`"flat"`/`"linear"`), `changepoint_prior_scale`, `seasonality_prior_scale`, `seasonality_mode`, `yearly_seasonality`, `MIN_MONTHS` (séries curtas) |
| Gabi | **LightGBM** global (`LGBMRegressor`, `objective="tweedie"`) | `n_estimators`, `learning_rate`, `num_leaves`, `max_depth`, `min_child_samples`, `subsample`, `colsample_bytree`, `reg_alpha`, `reg_lambda`, `tweedie_variance_power`, `LAGS` |
| Gabriel | **XGBoost** global (`XGBRegressor`, `objective="reg:tweedie"`) | `n_estimators`, `learning_rate`, `max_depth`, `min_child_weight`, `subsample`, `colsample_bytree`, `gamma`, `reg_alpha`, `reg_lambda`, `tweedie_variance_power`, `LAGS` |
| Gabriel | **Extra Trees** global (`ExtraTreesRegressor`, `criterion="poisson"`) | `n_estimators`, `max_depth`, `min_samples_split`, `min_samples_leaf`, `max_features`, `LAGS` |
| Leandro | **CatBoost** global (`CatBoostRegressor`, `loss_function="Tweedie:variance_power=1.5"`) + previsões na interface | `iterations`, `learning_rate`, `depth`, `l2_leaf_reg`, `border_count`, `bagging_temperature`, `LAGS` |
| **Todos** | **Baselines** (código comum, ver abaixo) | janela da média |

- **Previsor global** é **um único modelo treinado com as séries de todos os pacientes**. Ele aprende
  padrões comuns (ex.: o custo sobe nos meses depois do diagnóstico) que a série curta de um único
  paciente não mostra.
- **Prophet** é **local**: um modelo por paciente.
- Quem tem dois modelos compara os dois entre si e com os dos colegas: mesma coorte, mesmos cortes,
  mesmos cenários, mesmas métricas.

### Baselines (obrigatórios, iguais para todos, nos dois cenários)

Nenhum modelo vale a pena se não vencer estes:

1. **Zero:** prevê 0 em todos os meses.
2. **Média recente:** a média mensal dos últimos 3 e 12 meses, repetida em todo o horizonte
   (`NaiveForecaster(strategy="mean", window_length=...)` do sktime, ou `mean_last` da seção 4.6 do
   tutorial).
3. **Último ano repetido:** `NaiveForecaster(strategy="last", sp=12)`: os 12 últimos meses
   repetidos ano a ano. Só existe para séries com 12 meses ou mais.
4. **Croston** (`sktime.forecasting.croston.Croston`), clássico para demanda intermitente.

---

## Recursos e ferramentas

- Python 3.11, pandas, NumPy, **sktime**, **prophet**, scikit-learn, LightGBM, XGBoost, CatBoost,
  Optuna, SHAP, joblib, Plotly (os gráficos da interface são Plotly).
- Na sumatra, num ambiente próprio:
  `pip install sktime prophet lightgbm xgboost catboost scikit-learn optuna shap joblib plotly`.
- Agentes de programação (Claude, Copilot, ChatGPT, Gemini, Cursor) continuam incentivados, desde
  que o código final seja compreendido, revisado e validado por vocês.

---

## Diretrizes metodológicas essenciais

1. **AED das séries mensais:**
   - % de meses com custo por paciente (intermitência) e distribuição do custo mensal e anual
     (assimetria à direita);
   - sazonalidade anual (dezembro e janeiro);
   - **o custo em torno do diagnóstico:** custo médio por mês relativo à sentinela (−24 a +60
     meses), por câncer. Mostra se há uma mudança de patamar no diagnóstico e como o custo cai (ou
     não) nos anos seguintes, o que pesa na comparação entre os cenários e nos horizontes longos;
   - **custo anual nos 5 anos depois do diagnóstico**, por câncer, para quem ficou no plano: é a
     referência descritiva da PP1;
   - **saídas do plano** por ano depois do corte, por câncer;
   - o efeito da COVID-19 (2020–2021) no custo;
   - **o tamanho das séries em cada cenário:** distribuição dos meses de histórico no `plano` e no
     `sentinela`;
   - atraso de faturamento nos últimos meses da base;
   - pontos de corte candidatos para alto × baixo custo (percentis do custo anual).

2. **Transformação do alvo: cuidado com o log.** Na tarefa anterior avaliou-se o log do custo total
   por paciente. **Numa série com muitos zeros, o log1p no alvo subestima a soma**: o modelo aprende
   a média do log, e o `expm1` dessa média fica abaixo da média do custo. Em testes com séries
   diárias sintéticas, a soma caiu 94–96%; no mensal o efeito é menor, mas existe. Por isso:
   - **árvores:** alvo na escala original com **perda Tweedie** (ou Poisson), feita para valores ≥ 0
     com muitos zeros e cauda longa. O log1p pode ser usado **nas variáveis** (lags), não no alvo;
   - **Prophet:** na escala original, com as previsões negativas cortadas em 0;
   - quem quiser testar log no alvo deve mostrar o **erro do montante** e aplicar correção (ex.:
     smearing de Duan, ou um fator de calibração estimado na validação);
   - a heterocedasticidade continua sendo analisada nos **resíduos do custo paciente-ano**
     (resíduo × previsto, Breusch-Pagan), como na tarefa anterior.

3. **Sem vazamento.** Só entram o custo dos meses **até o corte** e a data. A coorte usa só o que se
   sabia no corte. As colunas de `pacientes.parquet` não entram como variável: muitas resumem o
   período inteiro.

4. **Divisão temporal.** Sem embaralhar. O teste (2025) só é usado na avaliação final.

5. **Validação por backtesting** (não K-fold). Hiperparâmetros são escolhidos **em cada cenário**
   pela média das métricas nos cortes de validação. O critério principal é o **MAE do custo total
   do paciente no horizonte** (1 ano no H12, 3 anos no H36); o erro do montante é o critério de
   desempate.

6. **Otimização de hiperparâmetros:** Grid, Random Search ou Optuna. Registrem **todas** as
   combinações e seus resultados em CSV, com o cenário.

7. **Métricas**, sempre em R$ (escala original), por modelo, cenário e horizonte, **no total e por
   câncer**:

   | nível | para quê | métricas |
   |---|---|---|
   | **paciente: total do horizonte** (1, 3 ou 5 anos) | a resposta da PP1 | MAE, MSE, RMSE, R², WAPE |
   | paciente × ano do horizonte (ano 1 a 5) | como o erro cresce com a distância | MAE, RMSE, WAPE, erro do montante |
   | paciente × mês | informação | MAE, RMSE, WAPE |
   | câncer × ano (montante) | por câncer | erro do montante (%), MAPE |
   | total (montante) | todos os pacientes | erro do montante (%) |

   - **WAPE** = Σ|erro| / Σ real: funciona com zeros.
   - **Erro do montante** = (Σ previsto − Σ real) / Σ real: positivo é previsão a mais. É o que a
     plataforma reporta.
   - O **MAPE** só é usado no montante (câncer × mês, total), onde não há zeros.
   - **Por tamanho do histórico desde a sentinela** (1–3, 4–6, 7–12, 13–24, 25+ meses; seção 4.8 do
     tutorial): é aqui que os dois cenários mais se diferenciam.
   - Também por **faixa de custo** (baixo × alto, corte definido no treino), e separando quem
     **ficou no plano o horizonte inteiro** de quem **saiu** (ver os cuidados nos horizontes longos).
   - Sempre lado a lado: **`plano` × `sentinela`** e as **baselines**.

8. **Rigor e reprodutibilidade:** seeds fixas, versões das bibliotecas registradas, código no
   repositório, previsões salvas no **formato padrão** (abaixo) e modelos serializados com o
   pré-processamento.

9. **Etapa posterior (preparar o terreno):** como na tarefa anterior, alto custo × baixo custo pode
   pedir dois modelos. Agora, na AED, caracterizem a distribuição e os cortes candidatos e, nos
   resultados, reportem as métricas por faixa.

---

## Código de apoio

O que é comum (coorte, início das séries, painel mensal, bottom-up, métricas, gráfico) está no
[TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), seção 4, e foi conferido na amostra. Abaixo vai o
específico dos modelos, como ponto de partida: ajustem e validem vocês.

### 1. Preparar (resumo do tutorial)

```python
import numpy as np
import pandas as pd
from pathlib import Path

COST = Path("/data/predicao-custo/custos")
CANCERS = ["pulmao", "prostata", "colorretal"]
SEED = 42

# um horizonte por vez; no teste: (12, 2024-12-31), (36, 2022-12-31), (60, 2020-12-31)
MONTHS = 12
CUTOFF = pd.Timestamp("2024-12-31")
END = CUTOFF + pd.offsets.MonthEnd(MONTHS)

# seções 4.2 a 4.6 do tutorial:
#   cohort_at, cohort, cancer_of     coorte no corte
#   STARTS["plano"|"sentinela"]      1º mês da série de cada paciente em cada cenário
#   panels, train[cenário]           séries mensais (meses sem procedimento = 0)
#   test                             o "real" do horizonte (o mesmo nos dois cenários)
#   mean_last, metrics               baseline de média e métricas

SCENARIO = "sentinela"          # rode tudo para "plano" e para "sentinela"
y_train = train[SCENARIO]
```

### 2. Baselines com sktime

O painel `(id_pessoa, mes)` já está no formato de painel do sktime: cada forecaster é ajustado em
cada paciente automaticamente.

```python
from sktime.forecasting.base import ForecastingHorizon
from sktime.forecasting.croston import Croston
from sktime.forecasting.naive import NaiveForecaster

fh = ForecastingHorizon(pd.date_range(CUTOFF + pd.Timedelta(days=1), END, freq="MS"), is_relative=False)
fallback = mean_last(y_train, 12)                     # reserva para séries curtas demais


def to_standard(y_pred, model, horizon):
    """Saída do sktime -> formato padrão. Onde o modelo não conseguiu prever (série curta demais),
    usa a média dos meses que existem; conte e declare quantos foram."""
    out = y_pred.rename(columns={"custo": "previsto"}).reset_index()
    short = out["previsto"].isna()
    out.loc[short, "previsto"] = out.loc[short, "id_pessoa"].map(fallback)
    print(f"{model}: {out.loc[short, 'id_pessoa'].nunique():,} pacientes na reserva")
    return out.assign(previsto=out["previsto"].clip(lower=0), modelo=model, cenario=SCENARIO,
                      corte=CUTOFF, horizonte=horizon)


baselines = {
    "media_3m": NaiveForecaster(strategy="mean", window_length=3),
    "media_12m": NaiveForecaster(strategy="mean", window_length=12),
    "ano_anterior": NaiveForecaster(strategy="last", sp=12),
    "croston": Croston(smoothing=0.1),
}
preds = [to_standard(f.fit(y_train).predict(fh), name, f"{MONTHS}m") for name, f in baselines.items()]
```

Se um forecaster der erro em vez de devolver vazio para séries curtas, separem os pacientes por
tamanho de série (ex.: `ano_anterior` só para quem tem 12 meses ou mais) e usem a reserva no resto.

### 3. Árvores como previsor global (XGBoost, LightGBM, CatBoost, Extra Trees)

A forma "sktime" de usar uma árvore como previsor é a **redução**: cada mês vira uma linha de
tabela, com os meses anteriores como variáveis, e a previsão é **recursiva** (o mês previsto vira
variável do mês seguinte):

```python
from lightgbm import LGBMRegressor
from sktime.forecasting.compose import make_reduction

forecaster = make_reduction(LGBMRegressor(objective="tweedie", random_state=SEED, verbose=-1),
                            window_length=12, strategy="recursive", pooling="global")   # 1 modelo para todos
```

Dois problemas na nossa base: o `make_reduction` prevê **um paciente por vez** (lento com milhares
de pacientes e muitas combinações de hiperparâmetros), e uma série mais curta que `window_length`
não forma janela, o que acontece muito no cenário `sentinela`. Por isso, usem o `make_reduction` só
como referência numa amostra de pacientes com séries longas, e a versão **vetorizada** abaixo na
coorte inteira. Ela prevê todos os pacientes de uma vez, e os meses **antes do início** da série
ficam vazios (`NaN`): o modelo sabe que ali não há histórico.

```python
LAGS = 12          # meses anteriores, um a um (hiperparâmetro: 3, 6, 12)


def _matrix(train):
    """Séries como matriz pacientes x meses (NaN antes do início), com LAGS meses vazios à esquerda."""
    m = train["custo"].unstack("mes")
    return m.index, m.columns, np.hstack([np.full((len(m), LAGS), np.nan), m.to_numpy()])


def _features(hist, age, month):
    """Variáveis de 1 mês previsto, para todos os pacientes de uma vez, só com custo e data:
    os LAGS meses anteriores (log1p), a média dos últimos 12, os meses desde o início da série
    (no cenário sentinela, o tempo desde o diagnóstico) e o mês do ano."""
    with np.errstate(all="ignore"):
        mean_12 = np.nanmean(hist[:, -12:], axis=1)                  # NaN se não há nenhum mês
    return np.column_stack([np.log1p(hist[:, -LAGS:]), np.log1p(mean_12), age,
                            np.full(len(hist), month)])


def fit_global(model, train):
    """1 modelo para todos os pacientes: cada mês (a partir do 2º da série) vira uma linha; alvo =
    custo do mês em R$ (perda Tweedie: muitos zeros)."""
    ids, months, x = _matrix(train)
    age = np.cumsum(~np.isnan(x), axis=1) - 1                       # posição na série (0 = 1º mês)
    X, y = [], []
    for j, mes in enumerate(months):
        col = LAGS + j
        ok = age[:, col] >= 1                                       # ao menos 1 mês de histórico
        if ok.any():
            X.append(_features(x[ok, :col], age[ok, col], mes.month))
            y.append(x[ok, col])
    return model.fit(np.vstack(X), np.concatenate(y))


def predict_global(model, train, end):
    """Recursivo e vetorizado: prevê o próximo mês de todos os pacientes de uma vez; a previsão entra
    no histórico do mês seguinte. Devolve (id_pessoa, mes, previsto) em R$."""
    ids, months, x = _matrix(train)
    age = (~np.isnan(x)).sum(axis=1)                                # meses de histórico no corte
    future = pd.date_range(months[-1] + pd.offsets.MonthBegin(1), end, freq="MS")
    out = np.empty((len(ids), len(future)))
    for j, mes in enumerate(future):
        out[:, j] = model.predict(_features(x, age + j, mes.month)).clip(min=0)
        x = np.column_stack([x, out[:, j]])
    pred = pd.DataFrame(out, index=ids, columns=future)
    return pred.rename_axis(columns="mes").stack().rename("previsto").reset_index()


from sklearn.base import clone
from xgboost import XGBRegressor

base = XGBRegressor(objective="reg:tweedie", tweedie_variance_power=1.5, n_estimators=300,
                    learning_rate=0.05, max_depth=4, random_state=SEED)
model = fit_global(clone(base), y_train)
pred = (predict_global(model, y_train, END)
        .assign(modelo="xgboost_global", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
```

- O mesmo `fit_global`/`predict_global` serve para qualquer regressor com `fit`/`predict`:
  `LGBMRegressor(objective="tweedie")`, `CatBoostRegressor(loss_function="Tweedie:variance_power=1.5")`,
  `ExtraTreesRegressor(criterion="poisson")`. XGBoost, LightGBM e CatBoost aceitam `NaN`; para o
  Extra Trees, troquem `NaN` por −1 nas variáveis (`np.nan_to_num(X, nan=-1)`).
- **Os meses desde o início da série** são a única variável que muda de sentido entre os cenários:
  no `plano`, é o tempo no plano; no `sentinela`, o tempo desde o diagnóstico. Vejam no SHAP como
  cada modelo a usa.
- **`LAGS`:** explorem 3, 6 e 12. Na recursão, os meses já previstos entram como lags com valores
  médios, enquanto no treino os lags eram reais (com muitos zeros). Em 36 e 60 passos isso pesa
  mais: olhem o erro por ano do horizonte. Decidam pela validação.
- **Alternativa para horizontes longos:** a estratégia **direta** (um modelo que prevê o custo do mês
  `h` à frente a partir do histórico no corte, com `h` como variável) não acumula erro. É extensão
  opcional; se usada, comparem com a recursiva.
- **Interpretação (SHAP):** `shap.TreeExplainer(model)` sobre uma amostra das linhas de treino. As
  colunas são os lags 1..`LAGS`, a média de 12 meses, os meses desde o início e o mês do ano.

### 4. Prophet (um modelo por paciente, em paralelo)

```python
import logging
from joblib import Parallel, delayed
from prophet import Prophet

MIN_MONTHS = 3        # séries mais curtas: a média dos meses que existem (declarar no relatório)


def prophet_patient(id_pessoa, series, end, **params):
    """1 Prophet para 1 paciente. series: custo mensal até o corte, na escala original."""
    future = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), end, freq="MS")
    if len(series) < MIN_MONTHS:
        yhat = np.full(len(future), series.mean())
    else:
        logging.getLogger("cmdstanpy").setLevel(logging.WARNING)      # o Prophet escreve muito no log
        m = Prophet(weekly_seasonality=False, daily_seasonality=False, **params).fit(
            pd.DataFrame({"ds": series.index, "y": series.to_numpy()}))
        yhat = m.predict(pd.DataFrame({"ds": future}))["yhat"].to_numpy()
    return pd.DataFrame({"id_pessoa": id_pessoa, "mes": future, "previsto": yhat.clip(min=0)})


def prophet_all(train, end, n_jobs=8, **params):
    """Um Prophet por paciente, em paralelo (n_jobs processos)."""
    by_patient = train["custo"].groupby(level="id_pessoa")
    parts = Parallel(n_jobs=n_jobs)(delayed(prophet_patient)(pid, s.droplevel("id_pessoa"), end, **params)
                                    for pid, s in by_patient)
    return pd.concat(parts, ignore_index=True)


pred = prophet_all(y_train, END, growth="flat", yearly_seasonality="auto")
pred = pred.assign(modelo="prophet", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m")
```

- **`growth`:** com `"linear"`, uma série curta (comum no `sentinela`) tende a extrapolar a
  tendência dos poucos meses que tem, e em 3 a 5 anos isso explode (para cima, ou para zero depois
  do corte em 0). Comparem `"flat"` e `"linear"` nos dois cenários e nos três horizontes.
- **`yearly_seasonality`:** a sazonalidade anual só é estimável com 2 anos ou mais de série; com
  `"auto"`, o Prophet decide sozinho.
- **Tempo:** séries mensais são curtas, então cada ajuste é rápido. Com `n_jobs=8` na sumatra,
  testem primeiro com 200–500 pacientes.
- O sktime tem o mesmo modelo como `sktime.forecasting.fbprophet.Prophet`, que já ajusta um por
  paciente no painel. É mais simples, mas não roda em paralelo nem trata as séries curtas.

### 5. Validação do H12 (3 cortes anuais)

Cada corte de validação tem a sua coorte e o seu histórico. Montem `STARTS` e o painel (tutorial,
seções 4.3 e 4.4) com a coorte do **último** corte de validação (`cohort = cohort_at(pd.Timestamp("2023-12-31"))`,
`END = pd.Timestamp("2024-12-31")`) e, em cada corte, filtrem só os pacientes já diagnosticados e
ainda no plano nele:

```python
panel = panels[SCENARIO]                                                 # montado com a coorte do último corte

results = []
for cut in pd.to_datetime(["2021-12-31", "2022-12-31", "2023-12-31"]):
    end = cut + pd.offsets.MonthEnd(12)
    p = panel[panel.index.get_level_values("id_pessoa").isin(cohort_at(cut)["id_pessoa"])]
    mes = p.index.get_level_values("mes")
    model = fit_global(clone(base), p[mes <= cut])                       # treina só com o que se sabia no corte
    pred = predict_global(model, p[mes <= cut], end)
    real = p.loc[(mes > cut) & (mes <= end), "custo"].groupby("id_pessoa").sum()
    previsto = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
    results.append(metrics(real, previsto).rename(cut))
pd.DataFrame(results).mean()                                             # média dos 3 cortes: escolhe os hiperparâmetros
```

`base` é o regressor com os hiperparâmetros da combinação testada. No H36, o mesmo laço com o corte
de 31/12/2019 e `MonthEnd(36)`.

### 6. Formato padrão das previsões

Todo modelo grava as previsões no mesmo formato (seção 4.6 do tutorial), um arquivo por modelo,
cenário e corte:

| `id_pessoa` | `mes` | `previsto` (R$, ≥ 0) | `modelo` | `cenario` (`"plano"`/`"sentinela"`) | `corte` | `horizonte` (`"12m"`/`"36m"`/`"60m"`) |
|---|---|---|---|---|---|---|

Assim as métricas, os gráficos e a interface usam o mesmo código para todos os modelos.

### 7. Métricas e gráficos

Use o bottom-up e as métricas das seções 4.7 e 4.8 do tutorial em cada nível da tabela da diretriz
7, e o gráfico da seção 4.9. Gráficos obrigatórios:

1. **Custo total por câncer ao longo do tempo:** linha mensal com o histórico, o real do horizonte
   (contínua) e a previsão (tracejada), com a data de corte marcada, nos horizontes de 1, 3 e 5
   anos. É o mesmo gráfico da aba **Custo por câncer** da interface. Um por modelo e cenário, e um
   comparando todos os modelos nos "3 cânceres".
2. **A resposta da PP1:** custo total projetado × real por paciente, em 1, 3 e 5 anos, por câncer
   (ex.: boxplot ou média com intervalo), para o melhor modelo de cada cenário.
3. **Erro por ano do horizonte** (ano 1 a 5): MAE e erro do montante de cada modelo, mostrando como
   a previsão piora com a distância.
4. **`plano` × `sentinela`:** MAE paciente-ano e erro do montante de cada modelo nos dois cenários,
   no total e por câncer.
5. **Erro pelo tamanho do histórico desde a sentinela** (1–3, 4–6, 7–12, 13–24, 25+ meses), por
   modelo, com as duas linhas (`plano` e `sentinela`).
6. **Previsto × real do custo total do paciente no horizonte**, em escala log, colorido por câncer,
   mais a distribuição dos resíduos.
7. **Exemplos de pacientes** (3 a 5, de cânceres e tempos de diagnóstico diferentes): barras do custo
   mensal (real), como no modo "mês" da interface, com a previsão dos dois cenários.

---

## Estrutura do relatório e boas práticas de reporte

Cada aluno elabora um relatório seguindo **TRIPOD-AI** e **PROBAST-AI**, cobrindo **cada modelo**:

1. **Introdução:** contexto (previsão de custo assistencial em oncologia, bottom-up) e objetivo.
2. **Base de dados:** origem (view requisitante, processamento de custo), período, coorte (critérios
   e nº de pacientes por câncer em cada corte e horizonte), os dois cenários de histórico (tamanho das séries em
   cada um), limitações (custo conhecido, itens sem valor, atraso de faturamento) e AED.
3. **Metodologia:**
   - modelo e por que serve a séries mensais intermitentes;
   - transformação do alvo e perda, com justificativa (ver diretriz 2);
   - variáveis (só custo e data) e como se evitou o vazamento;
   - regra para séries curtas (reserva) e quantos pacientes caíram nela, por cenário;
   - desenho temporal: cortes, horizontes, backtesting;
   - otimização: técnica, **todas** as combinações com o resultado de validação e o critério de
     escolha, por cenário;
   - treino final com os hiperparâmetros escolhidos.
4. **Resultados:**
   - **a resposta da PP1:** o custo total projetado por paciente no próximo ano, em 3 e em 5 anos,
     por câncer, com o erro de cada modelo;
   - métricas de teste em todos os níveis (paciente no horizonte, paciente × ano, câncer, total), nos
     três horizontes e nos dois cenários, comparadas com as baselines;
   - como o erro cresce do ano 1 ao ano 5;
   - **`plano` × `sentinela`**, inclusive pelo tamanho do histórico desde a sentinela;
   - recorte por câncer, por faixa de custo, e quem ficou × quem saiu do plano no horizonte;
   - **montante agregado:** soma prevista × soma real, por câncer e total;
   - análise de resíduos (paciente-ano) e os gráficos obrigatórios;
   - interpretabilidade: importância nativa e SHAP (árvores); componentes de tendência e
     sazonalidade (Prophet).
5. **Discussão e conclusão:** a resposta à PP1 (até onde o custo é previsível: 1, 3 ou 5 anos?),
   qual cenário funciona melhor e para quem, pontos fortes e fracos,
   comparação entre os próprios modelos e com os dos colegas, limitações (saída do plano, COVID,
   inflação, itens sem valor) e próximos passos (ex.: dois modelos para alto e baixo custo,
   estratégia direta para horizontes longos, imputar os itens sem valor).

---

## Entregáveis

- Código organizado no repositório: AED, preparo, modelos, avaliação e gráficos. Use as funções do
  tutorial e não duplique o preparo.
- **Previsões no formato padrão** (parquet), para os cortes de validação e de teste, nos três
  horizontes e nos dois cenários.
- Modelo final serializado com o pré-processamento (`joblib` para as árvores; no Prophet, os
  hiperparâmetros e o código para reajustar por paciente) e instruções de carga e previsão.
- Tabela consolidada de hiperparâmetros testados e resultados (CSV), com o cenário.
- Relatório em PDF seguindo a estrutura acima.

## Dicas

- **Comecem pela AED e pelas baselines.** Uma média dos últimos 12 meses costuma ser difícil de
  vencer no custo anual; saber isso cedo evita conclusões erradas.
- **Comecem pelo H12** e só depois passem ao H36 e ao H60: o código é o mesmo, mudam o corte e
  `MONTHS`.
- **Olhem o custo em torno do diagnóstico** antes de modelar: se ele muda de patamar na sentinela,
  isso explica boa parte da diferença entre os cenários.
- **Abram alguns pacientes na interface** (aba Paciente do app de custo, custo por mês) para ver
  como são as séries de verdade.
- **Prototipem com poucos pacientes** (200–500, amostra fixa com `SEED`) e só depois rodem a coorte
  inteira na sumatra (`nohup ... &`).
- **Olhem sempre o erro do montante.** Um modelo com bom MAE por paciente pode errar o total em 30%,
  e o total é o que a plataforma mostra.
- **Combinem desde o início** a coorte, os cortes, os cenários e o formato das previsões: só assim a
  comparação final é justa.
