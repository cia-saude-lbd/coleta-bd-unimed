# Tarefa de iniciação científica: GP_Custos_SERIH — previsão bottom-up do custo de pacientes oncológicos com séries temporais diárias

*Versão — novembro/2026*

**Objetivo geral:** prever o **custo total futuro de cada paciente oncológico** (câncer de pulmão,
próstata e colorretal) para **1 mês** e para **1 ano à frente**, a partir do **histórico de
procedimentos** do paciente e da sua **série temporal diária** de custos. A previsão é
**bottom-up**: o modelo prevê o custo de cada paciente **em cada dia**, e esses dias são somados
para dar o custo do paciente no mês e no ano. Depois, os pacientes são somados para dar o montante
de cada câncer e o total.

**O procedimento é a informação central.** O custo de um dia é a soma dos procedimentos feitos
nele, e o valor de cada procedimento é praticamente fixo pelo código. É o que o paciente vem
fazendo (quimioterapia em ciclos, radioterapia em sessões diárias, cirurgia, exames de controle)
que dita quanto ele vai gastar nos próximos dias. Os modelos de árvores (XGBoost, LightGBM,
CatBoost, Extra Trees) recebem esse histórico como variáveis. O **Prophet** e as baselines do
**sktime** servem de referência mínima.

Os modelos desta etapa entram no hub de modelos do **GP_Custos_SERIH**. As previsões serão
mostradas na interface de custo, que já mostra o custo de cada paciente por dia, mês e ano e o custo
de cada câncer ao longo do tempo.

---

## O que muda em relação à tarefa anterior

| | Tarefa anterior (regressão) | Esta tarefa (séries temporais) |
|---|---|---|
| Base | `View_Executante_Comorb_20k_tratado_adriano_TabICL.parquet` | processamento de custo em `/data/predicao-custo/custos/` |
| Unidade | 1 linha por paciente | 1 série diária por paciente (paciente × dia) |
| Alvo | custo total do paciente no período inteiro | custo **diário**, somado em **mês seguinte** e **12 meses seguintes** |
| Variáveis | atributos do paciente | **histórico de procedimentos até o corte** (o que fez, quanto custou, há quantos dias) + paciente + calendário |
| Divisão | aleatória 80/20, `random_state=42` | **temporal**: tudo antes da data de corte é treino, tudo depois é teste |
| Validação | K-fold (10 folds) | **backtesting**: várias datas de corte no passado |
| Modelos | ensembles de árvores sobre variáveis tabulares | árvores como previsores globais diretos (1 modelo para todos, com os procedimentos); Prophet e baselines como referência |
| Métricas | MAE, MSE, RMSE, R², MAPE | as mesmas + **WAPE** e **erro do montante**, em vários níveis (paciente-mês, paciente-ano, câncer, total) |

**Por que mudar:** a tarefa anterior previu o custo total do paciente sem a série no tempo e sem os
procedimentos, e não deu bons resultados. Por isso esta tarefa parte da série diária de cada
paciente e do seu histórico de procedimentos. Não há rodada sem procedimentos.

O que **continua igual**: rigor metodológico, reprodutibilidade (`SEED = 42`), mesma divisão para
todos, registro de todas as combinações de hiperparâmetros, interpretação (SHAP para as árvores),
recorte por tipo de câncer e por faixa de custo, e relatório seguindo **TRIPOD-AI** e **PROBAST-AI**.

---

## Base de dados

**Local (sumatra):** `/data/predicao-custo/custos/`. É o resultado do processamento de custo deste
repositório. Ele lê a view **requisitante** (as cobranças) e tem 1 linha por item cobrado, de 2015 a
2025 (as competências exatas estão em `manifesto.json`).

| arquivo | o que é | uso na tarefa |
|---|---|---|
| `series/diario/` | custo de cada paciente **por dia** (só os dias com procedimento) | **a série a prever** |
| `series/mensal/`, `series/anual/` | a soma exata do diário por mês e por ano | conferir o "real" |
| `series/por_cancer_mensal.parquet` | custo de todos os pacientes de cada câncer por mês | conferir o fim da base (atraso de faturamento) |
| `pacientes.parquet` | 1 linha por paciente: câncer, sentinela, sexo, nascimento, entrada/saída do plano... | coorte e variáveis do paciente |
| `procedimentos/` | cada item cobrado: código, descrição, grupo (`rotulo`), tipo, custo, oncológico, CID, especialidade... | **as principais variáveis**: o histórico de procedimentos até o corte |
| `detalhes/comorbidades/` | comorbidades com data | variáveis do paciente (contando só até o corte) |

**Como ler, montar o painel diário e evitar vazamento:** está tudo no
[TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), seções 2 e 4. **Leia antes de começar.** O código
desta tarefa usa as funções de lá (`daily_panel`, `procedure_features`, `training_table`,
`by_period`, `metrics`...).

### Pontos que precisam ser entendidos antes de modelar

- **Alvo = `custo` (custo total do dia).** Não use `custo_oncologico` como alvo: ele é só uma parte
  do custo. Como variável do **passado** (ex.: custo oncológico dos últimos 90 dias), pode entrar.
- **O procedimento dita o custo.** Na amostra, o mesmo código (`cod_prod_med`) tem sempre o mesmo
  valor: o custo de um dia é determinado por **quais** procedimentos o paciente fez. Confirmem isso
  na base inteira (seção 4.4 do tutorial). O histórico de procedimentos até o corte é a principal
  informação dos modelos.
- **A série é muito intermitente.** A maior parte dos dias de um paciente não tem custo: na amostra,
  mais de 99% dos dias-paciente valem 0. Isso muda tudo: métricas diárias são dominadas pelos zeros,
  e transformações como o log se comportam mal (ver diretriz 2).
- **Só existem os dias com procedimento.** Complete a série com 0 nos outros dias
  (`daily_panel` do tutorial).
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
se sabe quem vai sair. Reportem esses pacientes à parte.

### Data de corte e horizontes

- **Corte:** o último dia que o modelo pode ver. Nada depois dele entra no treino nem nas variáveis.
- **H1 (1 mês à frente):** os dias do mês seguinte ao corte.
- **H12 (1 ano à frente):** os dias dos 12 meses seguintes ao corte.

### Bottom-up

```
previsão diária por paciente ──soma──▶ paciente × mês ──soma──▶ paciente × ano (12 meses)
                                            │                         │
                                            └──── soma por câncer ────┴──▶ montante por câncer e total
```

Todos os modelos **preveem o dia**. O mês e o ano são sempre a **soma** das previsões diárias, nunca
um modelo separado.

### Como os procedimentos entram: o retrato no corte (previsão direta)

Os procedimentos do futuro não são conhecidos, então eles não podem entrar dia a dia no horizonte.
O modelo recebe o **retrato do paciente no corte** e a **distância** até o dia previsto:

```
corte c ── retrato: procedimentos e custo até c, dados do paciente ──┐
                                                                     ├──▶ custo do dia c + h
dia c + h ── h (1 a 365), dia da semana, mês, dias desde a sentinela ┘
```

- **Retrato** (`procedure_features` no tutorial): para cada **grupo de procedimento** (`rotulo`:
  quimioterapia, radioterapia, biópsia, tomografia, internação, consulta...), quantos fez e quanto
  custaram nos últimos 30, 90 e 365 dias, e há quantos dias fez o último. Mais o total, o oncológico
  e os dados do paciente (idade, sexo, câncer, dias desde a sentinela).
- **Treino com vários cortes do passado** (`training_table`): cada corte dá um retrato e o custo
  real dos dias seguintes. O alvo de todo corte de treino termina **até** o corte final.
- O modelo aprende, por exemplo, que "quem fez 15 sessões de radioterapia nos últimos 30 dias ainda
  tem custo alto nos próximos dias e depois cai", ou que "quem está em quimioterapia volta a ter
  custo a cada ~21 dias".
- É a estratégia **direta** (um modelo para todos os `h`). A estratégia **recursiva** (o dia
  previsto vira variável do seguinte) não serve aqui: ela exigiria prever também os procedimentos.
- Um modelo para o **H1** (treinado com `h` de 1 a ~31) e outro para o **H12** (`h` de 1 a 365).

### Datas combinadas (iguais para todos)

| etapa | corte(s) | prevê | uso |
|---|---|---|---|
| Validação H12 | 31/12/2023 | 2024 inteiro | escolher hiperparâmetros |
| Validação H1 | fim de cada mês, de 31/12/2023 a 30/11/2024 (12 cortes) | o mês seguinte a cada corte | escolher hiperparâmetros |
| **Teste H12** | **31/12/2024** | **2025 inteiro** | **avaliação final (uma vez só)** |
| **Teste H1** | **fim de cada mês, de 31/12/2024 a 30/11/2025 (12 cortes)** | **o mês seguinte a cada corte** | **avaliação final** |

- **Antes de tudo, confiram o fim da base.** Os últimos meses podem estar incompletos, porque as
  contas chegam com atraso (seção 4.1 do tutorial). Se 2025 estiver incompleto, recuem **todas** as
  datas um ano. A decisão é tomada **uma vez, em conjunto**, e vale para todos.
- **Cortes de treino** (antes de cada corte de validação ou teste): no H1, os 12 fins de mês
  anteriores; no H12, 4 fins de trimestre cujo ano seguinte termina até o corte (tutorial, seção
  4.6). Quantos cortes usar é um hiperparâmetro.
- **Histórico de procedimentos:** 1 ano antes de cada corte de treino (as janelas de 30, 90 e 365
  dias). Hiperparâmetro a explorar: as janelas.
- **No H1 de teste**, o modelo treinado para o corte de 31/12/2024 pode ser usado nos 12 cortes
  mensais só **refazendo o retrato** em cada corte (com os procedimentos até ele), sem retreinar,
  como seria na operação mensal. Retreinar a cada corte é opcional, mas deve ser declarado.
- Tudo o que tem aleatoriedade usa `SEED = 42`.

---

## Divisão de modelos entre os alunos (sugestão; ajustem entre vocês)

| Aluno(a) | Modelo(s) | Hiperparâmetros mínimos a explorar |
|---|---|---|
| Gabi | **LightGBM** global (`LGBMRegressor`, `objective="tweedie"`) | `n_estimators`, `learning_rate`, `num_leaves`, `max_depth`, `min_child_samples`, `subsample`, `colsample_bytree`, `reg_alpha`, `reg_lambda`, `tweedie_variance_power` |
| Gabi | **Prophet** (1 por paciente; referência) | `growth` (`"flat"`/`"linear"`), `changepoint_prior_scale`, `seasonality_prior_scale`, `seasonality_mode`, `weekly_seasonality`, `yearly_seasonality`, feriados (`add_country_holidays("BR")`), anos de histórico |
| Gabriel | **XGBoost** global (`XGBRegressor`, `objective="reg:tweedie"`) | `n_estimators`, `learning_rate`, `max_depth`, `min_child_weight`, `subsample`, `colsample_bytree`, `gamma`, `reg_alpha`, `reg_lambda`, `tweedie_variance_power` |
| Gabriel | **Extra Trees** global (`ExtraTreesRegressor`, `criterion="poisson"`) | `n_estimators`, `max_depth`, `min_samples_split`, `min_samples_leaf`, `max_features` |
| Leandro | **CatBoost** global (`CatBoostRegressor`, `loss_function="Tweedie:variance_power=1.5"`) + previsões na interface | `iterations`, `learning_rate`, `depth`, `l2_leaf_reg`, `border_count`, `bagging_temperature` |
| **Todos** | **Variáveis de procedimento** (código comum do tutorial) | nº de grupos (`GROUPS`: 10, 15, 25; códigos caros como grupos próprios), janelas (`WINDOWS`), nº de cortes de treino, `ZERO_FRAC` |
| **Todos** | **Baselines** (código comum, ver abaixo) | `window` da média |

- **Previsor global** é **um único modelo treinado com todos os pacientes**. Ele aprende padrões
  comuns (ex.: o que acontece com o custo depois de um ciclo de quimioterapia) que a série curta e
  cheia de zeros de um único paciente não mostra.
- **Prophet** é **local** (um modelo por paciente) e vê só a série de custo do paciente: é
  referência, como as baselines.
- Quem tem dois modelos compara os dois entre si e com os dos colegas: mesma coorte, mesmos cortes,
  mesmas variáveis, mesmas métricas.

### Baselines (obrigatórios, iguais para todos)

Nenhum modelo vale a pena se não vencer estes:

1. **Zero:** prevê 0 em todos os dias.
2. **Média recente:** a média diária dos últimos 90 e 365 dias, repetida no horizonte
   (`NaiveForecaster(strategy="mean", window_length=...)` do sktime, ou o exemplo da seção 4.7 do
   tutorial).
3. **Mesmo período do ano anterior:** `NaiveForecaster(strategy="last", sp=365)`.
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

1. **AED dos procedimentos** (o centro da tarefa):
   - o valor é fixo por código? (coeficiente de variação do valor de cada `cod_prod_med`);
   - quais grupos (`rotulo`) e códigos concentram o custo, no total e por câncer;
   - o ritmo de cada grupo: intervalo entre sessões de radioterapia, entre ciclos de
     quimioterapia, duração de um bloco de tratamento;
   - os procedimentos em torno do diagnóstico: o que acontece de −3 a +12 meses da sentinela, por
     câncer (a sequência biópsia → estadiamento → cirurgia/quimioterapia/radioterapia);
   - quanto pesam os itens **sem valor** (material, medicamento) em quantidade.

   **AED das séries:**
   - % de dias com custo por paciente (intermitência) e distribuição do custo diário, mensal e
     anual (assimetria à direita);
   - sazonalidade semanal (fim de semana quase sem custo) e anual (dezembro e janeiro);
   - **o custo em torno do diagnóstico:** custo médio por mês relativo à sentinela (−12 a +24
     meses), por câncer. É o padrão mais importante que os modelos precisam capturar;
   - atraso de faturamento nos últimos meses da base;
   - pacientes que saem do plano no horizonte;
   - pontos de corte candidatos para alto × baixo custo (percentis do custo anual).

2. **Transformação do alvo: cuidado com o log.** Na tarefa anterior avaliou-se o log do custo total
   por paciente. **Na série diária intermitente, o log1p no alvo quebra a soma.** O modelo aprende a
   média do log, e o `expm1` dessa média fica muito abaixo da média do custo. Nos nossos testes com
   séries sintéticas, a soma anual prevista ficou **94–96% abaixo** do real com log1p, tanto nas
   árvores quanto no Prophet. Por isso:
   - **árvores:** alvo na escala original com **perda Tweedie** (ou Poisson), feita para valores ≥ 0
     com muitos zeros e cauda longa. O log1p pode ser usado **nas variáveis**, não no alvo;
   - **Prophet:** na escala original, com as previsões negativas cortadas em 0;
   - quem quiser testar log no alvo deve mostrar o **erro do montante** e aplicar correção (ex.:
     smearing de Duan, ou um fator de calibração estimado na validação);
   - a heterocedasticidade continua sendo analisada nos **resíduos do custo paciente-ano**
     (resíduo × previsto, Breusch-Pagan), como na tarefa anterior.

3. **Sem vazamento.** Só entra o que se sabia no corte (tabela na seção 4.5 do tutorial):
   - os procedimentos só **até o corte** (`procedure_features` já filtra);
   - `custo_total`, `n_procedimentos` e `ultimo_procedimento` de `pacientes.parquet` resumem o
     período **inteiro** e não podem entrar: o retrato no corte substitui essas colunas;
   - o alvo dos cortes de treino termina **até** o corte final (`training_table` confere);
   - a escolha dos grupos (`GROUPS`) usa só o histórico até o corte;
   - calendário, `h` e "dias desde a sentinela" no dia previsto são conhecidos antes e podem entrar.

4. **Divisão temporal.** Sem embaralhar. O teste (2025) só é usado na avaliação final.

5. **Validação por backtesting** (não K-fold). Hiperparâmetros são escolhidos pela média das
   métricas nos cortes de validação. O critério principal é o **MAE do custo paciente-mês (H1)** e do
   **custo paciente-ano (H12)**; o erro do montante é o critério de desempate.

6. **Otimização de hiperparâmetros:** Grid, Random Search ou Optuna. Registrem **todas** as
   combinações e seus resultados em CSV.

7. **Métricas**, sempre em R$ (escala original), por modelo e horizonte, **no total e por câncer**:

   | nível | H1 | H12 | métricas |
   |---|---|---|---|
   | paciente × mês | o mês seguinte | cada um dos 12 meses | MAE, MSE, RMSE, R², WAPE |
   | paciente × ano | — | total dos 12 meses | MAE, MSE, RMSE, R², WAPE |
   | câncer × mês (montante) | sim | sim | erro do montante (%), MAPE |
   | total (montante) | sim | sim | erro do montante (%) |
   | paciente × dia | sim | sim | MAE e RMSE, só como informação (dominado pelos zeros) |

   - **WAPE** = Σ|erro| / Σ real: funciona com zeros.
   - **Erro do montante** = (Σ previsto − Σ real) / Σ real: positivo é previsão a mais. É o que a
     plataforma reporta.
   - O **MAPE** só é usado no montante (câncer × mês, total), onde não há zeros.
   - Também por **faixa de custo** (baixo × alto, corte definido no treino) e para os pacientes que
     **saíram do plano** no horizonte.
   - Sempre lado a lado com as **baselines**.

8. **Rigor e reprodutibilidade:** seeds fixas, versões das bibliotecas registradas, código no
   repositório, previsões salvas no **formato padrão** (abaixo) e modelos serializados com o
   pré-processamento.

9. **Etapa posterior (preparar o terreno):** como na tarefa anterior, alto custo × baixo custo pode
   pedir dois modelos. Agora, na AED, caracterizem a distribuição e os cortes candidatos e, nos
   resultados, reportem as métricas por faixa.

---

## Código de apoio

O que é comum (coorte, painel, procedimentos, tabelas de treino, bottom-up, métricas, gráfico) está
no [TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md), seção 4, e foi conferido na amostra. Abaixo vai o
específico dos modelos, como ponto de partida: ajustem e validem vocês.

### 1. Preparar (resumo do tutorial)

```python
import numpy as np
import pandas as pd
from pathlib import Path

COST = Path("/data/predicao-custo/custos")
CANCERS = ["pulmao", "prostata", "colorretal"]
SEED = 42

CUTOFF = pd.Timestamp("2024-12-31")
END_1M = CUTOFF + pd.offsets.MonthEnd(1)
END_12M = CUTOFF + pd.offsets.MonthEnd(12)
HISTORY_START = CUTOFF - pd.DateOffset(years=3) + pd.Timedelta(days=1)

# seções 4.2 a 4.6 do tutorial:
#   cohort_at, cohort, cancer_of        coorte no corte
#   daily_panel, panel, train, test_*   série diária (o "real" e as baselines)
#   proc, GROUPS, procedure_features    histórico de procedimentos e o retrato no corte
#   train_1m, train_12m                 tabelas de treino (vários cortes do passado)
#   X_test_1m, X_test_12m, FEATURES     o retrato no corte de teste, dia a dia do horizonte
```

### 2. Baselines com sktime

O painel `(id_pessoa, dia)` já está no formato de painel do sktime: cada forecaster é ajustado em
cada paciente automaticamente.

```python
from sktime.forecasting.base import ForecastingHorizon
from sktime.forecasting.croston import Croston
from sktime.forecasting.naive import NaiveForecaster

fh_12m = ForecastingHorizon(pd.date_range(CUTOFF + pd.Timedelta(days=1), END_12M, freq="D"), is_relative=False)
y_train = train[["custo"]]


def to_standard(y_pred, model, horizon):
    """Saída do sktime -> formato padrão (id_pessoa, dia, previsto, modelo, corte, horizonte)."""
    return (y_pred.rename(columns={"custo": "previsto"}).clip(lower=0).reset_index()
            .assign(modelo=model, corte=CUTOFF, horizonte=horizon))


baselines = {
    "media_90d": NaiveForecaster(strategy="mean", window_length=90),
    "media_365d": NaiveForecaster(strategy="mean", window_length=365),
    "ano_anterior": NaiveForecaster(strategy="last", sp=365),
    "croston": Croston(smoothing=0.1),
}
preds = [to_standard(f.fit(y_train).predict(fh_12m), name, "12m") for name, f in baselines.items()]
```

### 3. Árvores com o retrato no corte (XGBoost, LightGBM, CatBoost, Extra Trees)

Um modelo **global e direto**: cada linha é (paciente, dia do horizonte), as variáveis são o retrato
no corte mais `h` e o calendário, e o alvo é o custo do dia em R$.

```python
from sklearn.base import clone
from xgboost import XGBRegressor

def fit_direct(model, table, features=FEATURES):
    """1 modelo para todos os pacientes; alvo = custo do dia em R$ (perda Tweedie: muitos zeros).
    O peso compensa os dias sem custo que ficaram de fora do treino (ZERO_FRAC)."""
    return model.fit(table[features], table["custo"], sample_weight=table["peso"])


def predict_direct(model, X, name, horizon, cut=CUTOFF, features=FEATURES):
    """Previsão de cada paciente × dia, no formato padrão."""
    return (X[[]].reset_index()
            .assign(previsto=model.predict(X[features]).clip(min=0), modelo=name, corte=cut, horizonte=horizon))


base = XGBRegressor(objective="reg:tweedie", tweedie_variance_power=1.5, n_estimators=300,
                    learning_rate=0.05, max_depth=6, random_state=SEED)
models, preds = {}, []
for horizon, table, X in [("1m", train_1m, X_test_1m), ("12m", train_12m, X_test_12m)]:
    models[horizon] = fit_direct(clone(base), table)
    preds.append(predict_direct(models[horizon], X, "xgboost", horizon))
```

- O mesmo `fit_direct`/`predict_direct` serve para qualquer regressor com `fit`/`predict` e
  `sample_weight`: `LGBMRegressor(objective="tweedie")`,
  `CatBoostRegressor(loss_function="Tweedie:variance_power=1.5")`,
  `ExtraTreesRegressor(criterion="poisson")` (este não aceita `NaN`: preencha antes).
- **Um modelo por horizonte:** o do H1 treina com `h` de 1 a ~31; o do H12, de 1 a 365.
- **Novas variáveis de procedimento** entram em `procedure_features` (tutorial), e valem para
  todos: por exemplo, os códigos mais caros como grupos próprios, o nº de ciclos de quimioterapia,
  o intervalo médio entre sessões, a especialidade ou o tipo de atendimento. Sempre só até o corte.
- **Memória:** ver as notas da seção 4.6 do tutorial (`ZERO_FRAC`, `float32`, amostra de pacientes).

**Interpretação: quais procedimentos ditam o custo.** SHAP somado por grupo de procedimento:

```python
import shap

sample = train_12m[FEATURES].sample(5000, random_state=SEED)
values = shap.TreeExplainer(models["12m"]).shap_values(sample)     # Tweedie: na escala do log da média
importance = pd.Series(np.abs(values).mean(axis=0), index=FEATURES)
group_names = [*GROUPS, "demais", "total", "oncologico"]
group_of = lambda col: next((g for g in group_names if col.endswith(f"_{g}")), col)
importance.groupby(group_of).sum().sort_values(ascending=False)    # quimioterapia, radioterapia...
```

### 4. Prophet (um modelo por paciente, em paralelo)

```python
import logging
from joblib import Parallel, delayed
from prophet import Prophet


def prophet_patient(id_pessoa, series, end, **params):
    """1 Prophet para 1 paciente. series: custo diário (todos os dias) até o corte, na escala original."""
    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)      # o Prophet escreve muito no log
    m = Prophet(daily_seasonality=False, **params).fit(pd.DataFrame({"ds": series.index, "y": series.to_numpy()}))
    future = pd.DataFrame({"ds": pd.date_range(series.index[-1] + pd.Timedelta(days=1), end, freq="D")})
    yhat = m.predict(future)["yhat"].to_numpy()
    return pd.DataFrame({"id_pessoa": id_pessoa, "dia": future["ds"], "previsto": yhat.clip(min=0)})


def prophet_all(train, end, n_jobs=8, **params):
    """Um Prophet por paciente, em paralelo (n_jobs processos)."""
    by_patient = train["custo"].groupby(level="id_pessoa")
    parts = Parallel(n_jobs=n_jobs)(delayed(prophet_patient)(pid, s.droplevel("id_pessoa"), end, **params)
                                    for pid, s in by_patient)
    return pd.concat(parts, ignore_index=True)


pred = prophet_all(train, END_12M, growth="flat", weekly_seasonality=True, yearly_seasonality=True)
pred = pred.assign(modelo="prophet", corte=CUTOFF, horizonte="12m")
```

- **`growth` importa muito.** Nos testes com séries sintéticas sem tendência, `growth="linear"`
  extrapolou ruído (montante +24%) e `growth="flat"` acertou o montante (−1%) com erro por paciente
  menor que a baseline. Na base real, os pacientes com diagnóstico recente têm tendência: comparem os
  dois.
- **Tempo:** ~0,1–0,4 s por paciente. Com `n_jobs=8` na sumatra, ~10 mil pacientes levam alguns
  minutos por combinação. Testem primeiro com 200–500 pacientes.
- O sktime tem o mesmo modelo como `sktime.forecasting.fbprophet.Prophet`, que já ajusta um por
  paciente no painel. É mais simples, mas não roda em paralelo.

### 5. Backtesting do H1 (os 12 cortes mensais)

O modelo do H1 é treinado uma vez (para o corte de 31/12/2024) e, em cada corte mensal, só o
**retrato é refeito** com os procedimentos até aquele corte. Para isso, `proc` precisa ir até o
último corte (`procedure_features` filtra cada corte; os `GROUPS` continuam os escolhidos no treino):

```python
LAST_CUT = pd.Timestamp("2025-11-30")
proc = read_procedures(patients.loc[has_cancer, "id_pessoa"], HISTORY_START, LAST_CUT)

results = []
for cut in pd.date_range("2024-12-31", LAST_CUT, freq="ME"):            # teste; validação: 2023-12-31 a 2024-11-30
    end = cut + pd.offsets.MonthEnd(1)
    ids = cohort_at(cut)["id_pessoa"]                                    # a coorte de cada corte
    pred = predict_direct(models["1m"], direct_rows(cut, end, ids), "xgboost", "1m", cut)
    real = daily_panel(ids, cut + pd.Timedelta(days=1), end)
    r, p = by_period(real, "custo"), by_period(pred, "previsto")
    results.append(metrics(r, p.reindex(r.index, fill_value=0)).rename(cut))
pd.DataFrame(results)                                                    # 1 linha por corte
```

### 6. Formato padrão das previsões

Todo modelo grava as previsões no mesmo formato (seção 4.7 do tutorial), um arquivo por modelo e
corte:

| `id_pessoa` | `dia` | `previsto` (R$, ≥ 0) | `modelo` | `corte` | `horizonte` (`"1m"`/`"12m"`) |
|---|---|---|---|---|---|

Assim as métricas, os gráficos e a interface usam o mesmo código para todos os modelos.

### 7. Métricas e gráficos

Use `by_period` e `metrics` (seções 4.8 e 4.9 do tutorial) em cada nível da tabela da diretriz 7, e o
gráfico da seção 4.10. Gráficos obrigatórios:

1. **Custo total por câncer ao longo do tempo:** linha mensal com o histórico, o real do horizonte
   (contínua) e a previsão (tracejada), com a data de corte marcada. É o mesmo gráfico da aba
   **Custo por câncer** da interface. Um por modelo, e um comparando todos os modelos nos "3
   cânceres".
2. **Erro do montante por mês** (H1, os 12 cortes de teste), por modelo e por câncer.
3. **Previsto × real do custo paciente-ano** (H12), em escala log, colorido por câncer, mais a
   distribuição dos resíduos.
4. **Exemplos de pacientes** (3 a 5, de cânceres diferentes, em tratamentos diferentes): barras
   diárias do ano de teste (real), como no modo "dia" da interface, com a previsão diária, a soma
   mensal prevista × real e, antes do corte, os procedimentos que o paciente vinha fazendo.
5. **Quais procedimentos ditam o custo:** importância por grupo de procedimento (SHAP somado por
   grupo), no total e por câncer.

---

## Estrutura do relatório e boas práticas de reporte

Cada aluno elabora um relatório seguindo **TRIPOD-AI** e **PROBAST-AI**, cobrindo **cada modelo**:

1. **Introdução:** contexto (previsão de custo assistencial em oncologia, bottom-up) e objetivo.
2. **Base de dados:** origem (view requisitante, processamento de custo), período, coorte (critérios
   e nº de pacientes por câncer em cada corte), variáveis usadas, limitações (custo conhecido,
   itens sem valor, atraso de faturamento), AED dos procedimentos e AED das séries.
3. **Metodologia:**
   - modelo e por que serve a séries intermitentes;
   - transformação do alvo e perda, com justificativa (ver diretriz 2);
   - variáveis: o retrato de procedimentos no corte (grupos, janelas), paciente, `h` e calendário,
     e como se evitou o vazamento;
   - desenho temporal: previsão direta, cortes de treino, horizontes, backtesting;
   - otimização: técnica, **todas** as combinações com o resultado de validação e o critério de
     escolha;
   - treino final com os hiperparâmetros escolhidos.
4. **Resultados:**
   - métricas de teste em todos os níveis (paciente-mês, paciente-ano, câncer, total), H1 e H12,
     comparadas com as baselines;
   - recorte por câncer, por faixa de custo e para quem saiu do plano;
   - **montante agregado:** soma prevista × soma real, por câncer e total;
   - análise de resíduos (paciente-ano) e os gráficos obrigatórios;
   - interpretabilidade: importância nativa e SHAP por grupo de procedimento (árvores);
     componentes de tendência e sazonalidade (Prophet).
5. **Discussão e conclusão:** pontos fortes e fracos, comparação entre os próprios modelos e com os
   dos colegas, quais procedimentos mais pesam no custo futuro, limitações e próximos passos (ex.:
   dois modelos para alto e baixo custo, imputar os itens sem valor, códigos de procedimento mais
   finos).

---

## Entregáveis

- Código organizado no repositório: AED, preparo, modelos, avaliação e gráficos. Use as funções do
  tutorial e não duplique o preparo.
- **Previsões no formato padrão** (parquet), para os cortes de validação e de teste.
- Modelo final serializado com o pré-processamento (`joblib` para as árvores; no Prophet, os
  hiperparâmetros e o código para reajustar por paciente) e instruções de carga e previsão.
- Tabela consolidada de hiperparâmetros testados e resultados (CSV).
- Relatório em PDF seguindo a estrutura acima.

## Dicas

- **Comecem pela AED dos procedimentos e pelas baselines.** Entender o ritmo de cada tratamento
  (ciclos, sessões, blocos) orienta as variáveis. Uma média dos últimos 365 dias costuma ser difícil
  de vencer no custo anual; saber isso cedo evita conclusões erradas.
- **Abram alguns pacientes na interface** (aba Paciente do app de custo, procedimentos e custo por
  dia) para ver como os procedimentos se traduzem em custo antes de desenhar variáveis.
- **Prototipem com poucos pacientes** (200–500, amostra fixa com `SEED`) e só depois rodem a coorte
  inteira na sumatra (`nohup ... &`).
- **Olhem sempre o erro do montante.** Um modelo com bom MAE por paciente pode errar o total em 30%,
  e o total é o que a plataforma mostra.
- **Combinem desde o início** a coorte, os cortes e o formato das previsões: só assim a comparação
  final é justa.
