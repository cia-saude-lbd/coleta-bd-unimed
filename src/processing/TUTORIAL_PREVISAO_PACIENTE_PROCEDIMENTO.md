# Tutorial da tarefa 2: o custo do paciente com a contagem de procedimentos

Código da [TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md](TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md) (a
"tarefa 2"). A série continua sendo **o custo mensal de cada paciente**, a mesma da tarefa 1. A
novidade é que o modelo também vê **quantos procedimentos de cada rótulo o paciente teve até a data
de corte**, e as **variáveis auxiliares** do paciente: **sexo, idade e tipo de câncer** (seção 2.1).
**Os dois cenários continuam.**

> **As contagens nunca são previstas.** O modelo prevê o custo dos meses depois do corte usando só
> o que o paciente teve até o corte. Por isso só entram os modelos que aceitam variáveis conhecidas
> só no passado: as árvores e o TabPFN (previsão direta, seções 2 e 3) e o Timestral
> (covariáveis do passado, seção 4). AutoETS, AutoARIMA, Prophet e TimesFM precisariam das
> variáveis também nos meses futuros.

## 0. Antes de começar: o preparo da tarefa 1

Este tutorial **não repete** o que é igual à tarefa 1. Rodem antes, no mesmo notebook, o código do
[TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md) (o "tutorial da tarefa 1"):

| seção do tutorial da tarefa 1 | o que vem de lá |
|---|---|
| 4 (início) e 4.1 | `COST`, `SEED`, `DATA_START`, `MIN_HISTORY`, `MONTHS`, `CUTOFF`, `END` |
| 4.2 a 4.4 | `cohort_at`, `STARTS`, `month`, `panels`, `history`, `train`, `test`, `cohorts`, `common`, `cancer_of` |
| 4.6 a 4.8 | o formato padrão das previsões, o bottom-up e `metrics` |
| 5.2 | os regressores das árvores (perda Tweedie) |
| 5.4 | `SampledTabPFN` (TabPFN) e `timestral_all` (Timestral) |
| 5.5 | `VALIDATION_CUTS` e `GRID` |

Quando este tutorial cita "seção 4.4 do tutorial da tarefa 1", é desse arquivo. As seções 1 a 6
abaixo são deste arquivo.

## 1. Contar os procedimentos de cada rótulo, por paciente e mês

O rótulo é o `rotulo` da base, sem outro agrupamento. Só as consultas mudam: na base vêm com a
especialidade (`consulta: urologia`), e aqui viram todas `consulta`. O `rotulo` gravado não muda.

**Todos os itens contam, com ou sem valor.** A taxa e o medicamento da quimioterapia, a diária da
internação e o atendimento de urgência quase sempre vêm sem valor, mas dizem muito sobre o
tratamento. Por isso também entram os rótulos dos itens que nenhuma regra classifica
(`outros: material`, `outros: medicamento`, `outros: taxa`...). O **alvo** continua sendo o custo
conhecido (`series/mensal/`), como na tarefa 1.

```python
def task_group(rotulo):
    """rotulo -> rótulo da contagem: o próprio rótulo, com as consultas de todas as especialidades juntas."""
    return rotulo.str.replace(r"^consulta:.*$", "consulta", regex=True)


def count_items(ids, end):
    """Nº de itens de cada rótulo por paciente e mês, até `end`, com ou sem valor. Devolve
    (id_pessoa, mes) x rótulos, só com os meses que tiveram algum item. Um bucket por vez."""
    parts = []
    for f in sorted((COST / "procedimentos").glob("bucket=*.parquet")):
        items = pd.read_parquet(f, columns=["id_pessoa", "data", "rotulo"],
                                filters=[("id_pessoa", "in", ids), ("data", "<=", end)])
        items = items.assign(rotulo=task_group(items["rotulo"]), mes=month(items["data"]))
        parts.append(items.groupby(["id_pessoa", "mes", "rotulo"]).size())
    return pd.concat(parts).unstack("rotulo", fill_value=0).astype("int32")


def scenario_counts(counts, starts):
    """Só os meses do cenário: a partir do início da série de cada paciente (STARTS)."""
    first = counts.index.get_level_values("id_pessoa").map(starts)
    return counts[counts.index.get_level_values("mes") >= first]


counts = count_items(list(STARTS["plano"].index), END)
LABELS = list(counts.columns)                     # os rótulos das colunas: os mesmos para todos
counts_by = {name: scenario_counts(counts, starts) for name, starts in STARTS.items()}
print(f"{len(LABELS)} rótulos:", LABELS)
```

## 2. Previsão direta: os atributos na data de corte

Na tarefa 1, as árvores preveem **um mês por vez** e usam o mês previsto como variável do mês
seguinte (recursivo). Isso não funciona aqui: para prever fevereiro seria preciso saber as contagens
de janeiro, que ainda não aconteceram. Por isso a previsão é **direta**:

- **os atributos são calculados na data de corte**, uma vez: o custo dos últimos meses e, de cada
  rótulo, quantos itens o paciente teve nos últimos 3 meses, nos últimos 12 meses e no histórico
  inteiro do cenário;
- **cada linha é (paciente, data de corte, `h`)**, onde `h` é quantos meses à frente se prevê (1 a
  12, 36 ou 60). O alvo é o custo do mês corte + `h`;
- **o treino usa como datas de corte os 31/dez dos anos anteriores** ao corte (2016, 2017...), com
  os alvos que já aconteceram até o corte. Assim o modelo aprende "com o que se sabia em dez/2018,
  quanto o paciente custou em mar/2019", sem nunca ver o futuro.

```python
WINDOWS = (3, 12)         # contagens nos últimos 3 e 12 meses; e no histórico inteiro do cenário


def origin_features(panel, counts, cut, lags=12):
    """1 linha por paciente com MIN_HISTORY meses de série ou mais no corte, só com o que se sabe até
    ele: o custo dos `lags` meses anteriores, a média dos últimos 12, os meses de série e, de cada
    rótulo, o nº de itens nos últimos 3 e 12 meses e no histórico inteiro (log1p no custo e nas
    contagens)."""
    last = cut.to_period("M").start_time                               # o mês do corte
    cost = history(panel, cut)["custo"].unstack("mes")                 # pacientes x meses (NaN antes do início)
    months = lambda n: pd.date_range(end=last, periods=n, freq="MS")
    X = np.log1p(cost.reindex(columns=months(lags)))
    X.columns = [f"custo_lag{k}" for k in range(lags, 0, -1)]         # custo_lag1 = o mês do corte
    X["custo_media_12m"] = np.log1p(cost.reindex(columns=months(12)).mean(axis=1))
    X["meses_de_serie"] = cost.notna().sum(axis=1)                     # no sentinela: meses desde o diagnóstico
    c = counts[(counts.index.get_level_values("mes") <= last)
               & counts.index.get_level_values("id_pessoa").isin(X.index)]
    c_month = c.index.get_level_values("mes")
    windows = [(f"{w}m", c[c_month > last - pd.DateOffset(months=w)]) for w in WINDOWS] + [("total", c)]
    for name, part in windows:
        n = part.groupby(level="id_pessoa").sum().reindex(index=X.index, columns=LABELS, fill_value=0)
        X = X.join(np.log1p(n).add_prefix(f"n_{name}_"))
    return X


def train_cuts(cut):
    """As datas de corte do treino: os 31/dez antes do corte."""
    return [pd.Timestamp(f"{y}-12-31") for y in range(DATA_START.year + 1, cut.year)]


def direct_table(panel, counts, cut, horizon, lags=12):
    """Linhas de treino: em cada 31/dez antes do corte, os atributos de cada paciente, o mês à frente
    `h` e o mês do ano previsto; alvo = custo do mês (R$). Só entram os meses até o corte."""
    last = cut.to_period("M").start_time
    parts = []
    for origin in train_cuts(cut):
        X = origin_features(panel, counts, origin, lags)
        for h in range(1, horizon + 1):
            target = origin.to_period("M").start_time + pd.DateOffset(months=h)
            if target > last:                                          # ainda não aconteceu no corte
                break
            y = panel["custo"].xs(target, level="mes").reindex(X.index)
            parts.append(add_aux(X.assign(h=h, mes_do_ano=target.month), target)     # seção 2.1
                         .assign(alvo=y.to_numpy()))
    return pd.concat(parts)


def fit_direct(model, panel, counts, cut, horizon, lags=12):
    """1 modelo para todos os pacientes e todos os meses à frente. Perda Tweedie: muitos zeros."""
    t = direct_table(panel, counts, cut, horizon, lags)
    return model.fit(t.drop(columns="alvo").to_numpy(dtype=float), t["alvo"].to_numpy())


def predict_direct(model, panel, counts, cut, horizon, lags=12):
    """O custo de cada paciente nos `horizon` meses depois do corte, com os atributos do corte.
    Devolve (id_pessoa, mes, previsto) em R$."""
    X = origin_features(panel, counts, cut, lags)
    first = cut.to_period("M").start_time
    parts = []
    for h in range(1, horizon + 1):
        target = first + pd.DateOffset(months=h)
        Xh = add_aux(X.assign(h=h, mes_do_ano=target.month), target)                   # seção 2.1
        prev = model.predict(Xh.to_numpy(dtype=float)).clip(min=0)
        parts.append(pd.DataFrame({"id_pessoa": X.index, "mes": target, "previsto": prev}))
    return pd.concat(parts, ignore_index=True)


def feature_names(lags=12):
    """Os nomes das colunas, na ordem em que entram no modelo (para importância e SHAP)."""
    return ([f"custo_lag{k}" for k in range(lags, 0, -1)] + ["custo_media_12m", "meses_de_serie"]
            + [f"n_{w}_{r}" for w in [*(f"{w}m" for w in WINDOWS), "total"] for r in LABELS]
            + ["h", "mes_do_ano"] + AUX + ["idade"])
```

- A coluna `n_12m_quimioterapia` é o nº de itens de quimioterapia nos 12 meses até o corte; o mesmo
  para cada rótulo. São `3 × len(LABELS)` colunas de contagem, mais as de custo, `h` e o mês do ano.
- Os meses à frente que o treino nunca viu ficam com o padrão do maior `h` visto. No horizonte de 5
  anos (corte 31/12/2019), o treino só tem alvos até 3 anos à frente (corte de treino em
  31/12/2016): olhem o erro por ano do horizonte.
- No `sentinela`, quase não há pacientes com 24 meses de série nos cortes de treino mais antigos: o
  treino do horizonte de 5 anos é pequeno nesse cenário.

### 2.1 As variáveis auxiliares: sexo, idade e tipo de câncer

Vêm de `pacientes.parquet`. **Não são vazamento**: o valor delas no futuro já é conhecido na data de
corte. O sexo e o câncer não mudam; a idade muda, mas se calcula pela data de nascimento para
**qualquer** mês. Por isso a idade entra **no mês previsto** de cada linha (muda com `h`), e o sexo e o
câncer são iguais em todas as linhas do paciente.

```python
AUX = ["sexo", "cancer_pulmao", "cancer_prostata", "cancer_colorretal"]     # fixos; a idade vem à parte

aux = pd.read_parquet(COST / "pacientes.parquet", columns=["id_pessoa", "sexo", "data_nascimento", *AUX[1:]],
                      filters=[("id_pessoa", "in", list(STARTS["plano"].index))]).set_index("id_pessoa")
aux["sexo"] = aux["sexo"].map({"M": 1.0, "F": 0.0})      # "I" (indeterminado, ~1%) e vazio -> NaN
aux[AUX[1:]] = aux[AUX[1:]].astype("float")              # 1 = tem o câncer (pode ter mais de um)
aux["data_nascimento"] = pd.to_datetime(aux["data_nascimento"])
print("sem sexo:", aux["sexo"].isna().sum(), "| sem data de nascimento:", aux["data_nascimento"].isna().sum())


def add_aux(X, target):
    """X (1 linha por paciente) + sexo, os 3 cânceres e a idade, em anos, no mês previsto `target`."""
    p = aux.reindex(X.index)
    idade = (target - p["data_nascimento"]).dt.days / 365.25
    return X.assign(**{c: p[c].to_numpy() for c in AUX}, idade=idade.to_numpy())
```

- `direct_table` e `predict_direct` (acima) já chamam `add_aux`: rodem este bloco **antes** de
  treinar (seção 3). As colunas entram no fim, depois de `h` e `mes_do_ano` (`feature_names` já as
  inclui).
- Paciente sem sexo ou sem data de nascimento fica com vazio (`NaN`): as árvores e o TabPFN lidam com
  isso. Anotem quantos são (o `print` acima).
- **Confiram:** numa `direct_table`, a `idade` de um paciente cresce com `h` (1/12 de ano por mês) e
  `sexo` e `cancer_*` são iguais em todas as linhas dele.

## 3. Treinar e prever

Os mesmos regressores da seção 5.2 do tutorial da tarefa 1 (perda Tweedie) e o `SampledTabPFN` da seção 5.4 do tutorial da tarefa 1:

```python
from sklearn.base import clone
from lightgbm import LGBMRegressor

SCENARIO = "sentinela"          # rode tudo para "plano" e para "sentinela"
panel, cnt = panels[SCENARIO], counts_by[SCENARIO]

regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1)
model = fit_direct(clone(regressor), panel, cnt, CUTOFF, MONTHS, lags=12)
pred = (predict_direct(model, panel, cnt, CUTOFF, MONTHS, lags=12)
        .assign(modelo="lightgbm", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
pred.to_parquet(f"previsoes_lightgbm_{SCENARIO}_{MONTHS}m_contagens.parquet", index=False)

# XGBoost e CatBoost: troquem o regressor (seção 5.2 do tutorial da tarefa 1). TabPFN (seção 5.4 do tutorial da tarefa 1):
#   model = fit_direct(SampledTabPFN(), panel, cnt, CUTOFF, MONTHS, lags=12)
```

- `pred` já está no formato padrão (seção 4.6 do tutorial da tarefa 1): entra direto nas seções 4.7 e 4.8 do tutorial da tarefa 1.
- Os modelos treinam com `clone(...)`, sem estado de uma rodada para outra.
- O TabPFN aceita até 500 colunas; com 43 rótulos são 150 (com as 5 das variáveis auxiliares).

## 4. Timestral com as contagens (covariáveis do passado)

O Timestral não precisa da previsão direta: ele recebe a série de custo de cada paciente até o corte
e, junto, **a série de contagens de cada rótulo nos mesmos meses** (`past_covariates`). Ele usa as
contagens para prever o custo, mas não as prevê, e elas não existem depois do corte: é exatamente o
nosso caso.

```python
def past_counts(train, counts):
    """As contagens de cada rótulo nos mesmos pacientes e meses de `train` (log1p; NaN antes do início
    da série, como no custo): (pacientes, rótulos, meses), na ordem que `timestral_all` usa."""
    m = train["custo"].unstack("mes").sort_index(axis=1)
    full = counts.reindex(train.index, fill_value=0)                  # 0 = mês sem nenhum item do rótulo
    arr = np.stack([full[r].unstack("mes").reindex(index=m.index, columns=m.columns).to_numpy(np.float32)
                    for r in LABELS], axis=1)
    return np.log1p(arr)


def past_aux(train):
    """As variáveis auxiliares (seção 2.1) nos mesmos pacientes e meses de `train`: sexo e câncer constantes
    e a idade de cada mês (NaN antes do início da série): (pacientes, 5, meses)."""
    m = train["custo"].unstack("mes").sort_index(axis=1)
    p = aux.reindex(m.index)
    outside = m.isna().to_numpy()                                      # meses antes do início da série
    series = [np.repeat(p[c].to_numpy(np.float32)[:, None], m.shape[1], axis=1) for c in AUX]
    months = m.columns.to_numpy()
    idade = (months[None, :] - p["data_nascimento"].to_numpy()[:, None]) / np.timedelta64(1, "D") / 365.25
    series.append(idade.astype(np.float32))
    arr = np.stack(series, axis=1)
    arr[np.repeat(outside[:, None, :], arr.shape[1], axis=1)] = np.nan
    return arr


y_train = history(panel, CUTOFF)
past = np.concatenate([past_counts(y_train, cnt), past_aux(y_train)], axis=1)   # rótulos + 5 auxiliares
pred = (timestral_all(y_train, END, past=past)
        .assign(modelo="timestral_28m", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
pred.to_parquet(f"previsoes_timestral_{SCENARIO}_{MONTHS}m_contagens.parquet", index=False)
```

- É o mesmo `timestral_all` da tarefa 1 (seção 5.4 do tutorial da tarefa 1); só muda o `past=`. Assim a diferença entre as
  duas tarefas, no Timestral, vem só das contagens e das variáveis auxiliares.
- As variáveis auxiliares entram como mais covariáveis do passado: o sexo e o câncer repetidos em todos
  os meses e a idade de cada mês.
- A matriz de contagens tem pacientes × rótulos × meses: na base inteira, alguns GB de memória. Se
  faltar memória, montem `past_counts` por lote de pacientes.

## 5. Validação com Grid Search

Igual à seção 5.5 do tutorial da tarefa 1: os mesmos `VALIDATION_CUTS`, a mesma grade e a mesma regra de escolha. O
`window_length` da grade é o `lags` (meses de custo anteriores). O erro é o do custo total do
paciente no horizonte, só na coorte de cada corte:

```python
from sklearn.model_selection import ParameterGrid

mes = panel.index.get_level_values("mes")


def validate_direct(make_model, lags, months=12):
    """Erro médio de uma combinação nos cortes de validação. make_model() devolve um modelo novo."""
    results = []
    for cut in VALIDATION_CUTS:
        end = cut + pd.offsets.MonthEnd(months)
        model = fit_direct(make_model(), panel, cnt, cut, months, lags)
        pred = predict_direct(model, panel, cnt, cut, months, lags)
        ids = set(cohort_at(cut)["id_pessoa"]) & set(history(panel, cut).index.get_level_values("id_pessoa"))
        in_cohort = panel.index.get_level_values("id_pessoa").isin(ids)
        real = panel.loc[(mes > cut) & (mes <= end) & in_cohort, "custo"].groupby("id_pessoa").sum()
        previsto = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
        results.append(metrics(real, previsto))
    return pd.DataFrame(results).mean()


rows = []
for params in ParameterGrid(GRID):                                     # a grade da seção 5.5 do tutorial da tarefa 1
    lags = params["window_length"]
    regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1,
                              **{k: v for k, v in params.items() if k != "window_length"})
    err = validate_direct(lambda: clone(regressor), lags)
    rows.append({**params, "cenario": SCENARIO, "horizonte": "12m", **err})

grid = pd.DataFrame(rows)
grid = (grid.assign(montante_abs=grid["erro_montante_%"].abs())
        .sort_values(["MAE", "montante_abs"]).drop(columns="montante_abs"))
grid.to_csv("hiperparametros_lightgbm_contagens.csv", index=False)     # a 1ª linha é a escolhida
```

- TabPFN: a grade é só `lags` (3, 6, 12): `validate_direct(lambda: SampledTabPFN(), lags)`.
- Timestral: a grade é o tamanho do modelo (28M, 209M). No laço de `validate_direct`, troquem as
  linhas do `model` e do `pred` por
  `hist = history(panel, cut)` e
  `pred = timestral_all(hist, end, model=..., past=np.concatenate([past_counts(hist, cnt), past_aux(hist)], axis=1))`.
- As regras de 3 anos, 5 anos, teste extra e datas cheias são as da seção 5.5 do tutorial da tarefa 1.

## 6. Métricas, comparação com a tarefa 1 e os procedimentos que mais pesam

**As métricas são as da tarefa 1.** O `pred` das seções 3 e 4 entra como `pred` nas seções 4.7
e 4.8 do tutorial da tarefa 1, e o resto é igual (inclusive as duas comparações entre os cenários).

**Tarefa 1 × esta tarefa**, no mesmo modelo, cenário, horizonte e recorte:

```python
t1 = pd.read_csv("metricas_lightgbm.csv")
t2 = pd.read_csv("metricas_lightgbm_contagens.csv")
comp = t1.merge(t2, on=["modelo", "cenario", "horizonte", "recorte"], suffixes=("_tarefa1", "_contagens"))
comp[["modelo", "cenario", "horizonte", "recorte", "MAE_tarefa1", "MAE_contagens", "WAPE_tarefa1", "WAPE_contagens"]]
```

**Quais procedimentos mais pesam** na previsão (árvores): a importância de cada coluna, somada por
rótulo (as 3 janelas juntas):

```python
imp = pd.Series(model.feature_importances_, index=feature_names(12))
by_label = imp.filter(regex="^n_").groupby(lambda c: c.split("_", 2)[2]).sum()
print(by_label.sort_values(ascending=False).head(15))
print(imp.drop(imp.filter(regex="^n_").index).sort_values(ascending=False))   # custo, h, mês do ano e auxiliares

# SHAP: shap.TreeExplainer(model), com as colunas nomeadas por feature_names(12)
```
