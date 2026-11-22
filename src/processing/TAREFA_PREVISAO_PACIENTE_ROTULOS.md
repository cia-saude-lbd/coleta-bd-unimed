# Tarefa do coordenador (NÃO é dos ICs): paciente × n_procedimento por rótulo

*Versão — novembro/2026. Só para o coordenador; os ICs não usam este documento.*

Duas partes:

- **Parte A — as tabelas de contagem mensal** (paciente × mês × `n_<procedimento>`):
  - **por rótulo** (~37 colunas);
  - **por grupo** (as 8 categorias), para comparar.
- **Parte B — a previsão com as contagens:** o custo mensal do paciente (só `sentinela`), com o que
  ele fez até a data de corte (quantos itens de cada rótulo ou grupo) e as variáveis do paciente.
  A previsão é **direta**: os atributos são calculados na data de corte e cada linha é um mês à frente.

> **Relação com a tarefa 2 dos ICs:** a tarefa 2 deles
> ([TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md](TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md)) prevê o
> **custo** por grupo (câncer × grupo e paciente × grupo), com a mesma estratégia de séries da tarefa
> 1, e **não usa contagens**: na previsão recursiva, as contagens seriam necessárias também nos meses
> futuros. Esta tarefa testa o outro caminho: contar o que o paciente fez até o corte e usar a
> contagem como informação, sem nunca prevê-la. A coorte, as datas, a grade e as métricas são as
> mesmas, então os resultados se comparam direto.

**As perguntas da parte B:** saber o que o paciente fez até o corte melhora a previsão do custo dele?
Contar no detalhe (cada rótulo: quimioterapia separada de radioterapia, tomografia separada de
ressonância...) prevê melhor do que contar por grupo? E quais rótulos mais pesam?

**Como medir:** o mesmo modelo, com a mesma coorte, cortes, grade e métricas da tarefa 1 (`sentinela`).
A diferença de erro entre "grupos" e "rótulos" é o efeito do detalhe da contagem; a diferença para a
tarefa 1 e para a parte 2 dos ICs é o efeito das contagens.

---

## Parte A — as tabelas de contagem mensal

Uma linha por paciente e mês com algum item; uma coluna por rótulo (ou grupo) com o **nº de itens**
naquele mês. **Todos os itens contam, com ou sem valor** (a taxa e o medicamento da quimioterapia e a
diária da internação vêm sem valor, mas dizem em que fase do tratamento o paciente está).

- **Rótulos:** o `rotulo` da base, com duas junções (as mesmas do notebook
  `src/analysis/05_grupos_tarefa2.ipynb`): todas as consultas viram `consulta`, e todo rótulo que
  começa com "outros" (`outros: material`, `outros: taxa`...) vira `outros: servico complementar`.
- **Grupos:** a `categoria` da base (as 8 categorias de `LABEL_CATEGORIES`).
- **Pacientes:** só os `cancer_com_sentinela` (os únicos que entram na previsão). Todos os meses são
  gravados; quem usa a tabela filtra a partir do diagnóstico e até o corte.
- Os nomes das colunas vão sem acento e com `_` (`procedimentos_oncologicos`,
  `cirurgia_e_procedimentos`, `outros_servico_complementar`).

```python
import re
import unicodedata
from pathlib import Path

import pandas as pd

COST = Path("/data/predicao-custo/custos")
OUT = Path("/data/predicao-custo/contagens")
OTHERS = "outros: servico complementar"
GROUP_COLS = ["consultas_ambulatoriais", "exames_laboratoriais", "exames_de_imagem", "procedimentos_oncologicos",
              "internacao", "cirurgias", "outros_exames", "servicos_complementares"]


def slug(text):
    """'procedimentos oncologicos' -> 'procedimentos_oncologicos' (para o nome da coluna)."""
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def count_label(rotulo):
    """O rótulo da contagem: todas as consultas em `consulta`, todos os "outros" em OTHERS."""
    return (rotulo.str.replace(r"^consulta:.*$", "consulta", regex=True)
                  .str.replace(r"^outros.*$", OTHERS, regex=True))


# nomes próprios: não sobrescrevem o `patients` e o `ids` do preparo da tarefa 1 no mesmo notebook
people = pd.read_parquet(COST / "pacientes.parquet", columns=["id_pessoa", "grupo"])
count_ids = people.loc[people["grupo"] == "cancer_com_sentinela", "id_pessoa"].tolist()

by_label, by_group = [], []
for f in sorted((COST / "procedimentos").glob("bucket=*.parquet")):    # um bucket por vez
    items = pd.read_parquet(f, columns=["id_pessoa", "data", "rotulo", "categoria"],
                            filters=[("id_pessoa", "in", count_ids)])
    items["mes"] = items["data"].dt.to_period("M").dt.start_time
    items["rotulo"] = count_label(items["rotulo"].astype(str))
    items["categoria"] = items["categoria"].astype(str)
    by_label.append(items.groupby(["id_pessoa", "mes", "rotulo"]).size())
    by_group.append(items.groupby(["id_pessoa", "mes", "categoria"]).size())


def wide(parts):
    """(id_pessoa, mes, coluna) -> uma coluna por rótulo/grupo, nomes sem acento."""
    w = pd.concat(parts).groupby(level=[0, 1, 2]).sum().unstack(fill_value=0).astype("int32")
    w.columns = [slug(c) for c in w.columns]
    return w


rotulos = wide(by_label)
grupos = wide(by_group)
print("sem grupo:", grupos.drop(columns=GROUP_COLS, errors="ignore").sum().to_dict())   # deve ser vazio
grupos = grupos.reindex(columns=GROUP_COLS, fill_value=0)

# conferência: as duas tabelas contam os mesmos itens
assert (rotulos.sum(axis=1) == grupos.sum(axis=1)).all()

OUT.mkdir(parents=True, exist_ok=True)
grupos.reset_index().to_parquet(OUT / "grupos_mensal.parquet", index=False)
rotulos.reset_index().to_parquet(OUT / "rotulos_mensal.parquet", index=False)
print(f"{len(grupos):,} pacientes-mês | {rotulos.shape[1]} rótulos | {grupos.shape[1]} grupos")
```

- **Se a base da sumatra foi processada antes da coluna `categoria`**, rode
  `main.py cost categories` (grava só a coluna) ou leia sem ela e faça o mapeamento no notebook, com
  a mesma regra do processamento:

  ```python
  from trajectories.config.rules import LABEL_CATEGORIES
  from trajectories.core.build.categories import label_category

  items["categoria"] = label_category(items["rotulo"], LABEL_CATEGORIES)   # antes do count_label
  ```

  A tarefa 2 dos ICs também lê a `categoria` de `procedimentos/` (para o custo por grupo): ela
  precisa existir na base antes de eles começarem.
- O `print` de "sem grupo" mostra itens cujo rótulo não tem categoria: deve sair vazio (`{}`).
- A leitura passa pela base de procedimentos inteira, um bucket por vez: demora. Rode uma vez; as
  duas tabelas servem para todos os cortes.

---

## Parte B — a previsão com as contagens

Roda no mesmo notebook, depois das **seções 0 a 3 do
[tutorial 2](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_2.md)** (o preparo da tarefa 1 só com o
`sentinela`, o custo por grupo, as séries e as variáveis do paciente). De lá vêm `panel`, `STARTS`,
`SCENARIO`, `history`, `cohort_at`, `metrics`, `aux`, `CANCER_COLS`, `comorb`, `slug`,
`top_comorbidities`, `comorbidity_features` e, do tutorial 1, `VALIDATION_CUTS`, `GRID`,
`SampledTabPFN` e `timestral_all`. Para o Timestral (B.3), rode também as definições de
`KNOWN_CHANNELS` e `known_patient` do bloco "TimesFM e Timestral com as variáveis" da seção 5 (só as
definições, sem a previsão).

### B.1 As contagens

Escolha a tabela: **rótulos** ou **grupos** (rode a parte B duas vezes, uma com cada, para comparar).
Todo o resto usa `counts` e `COUNT_COLS`:

```python
KIND = "rotulos"                    # "rotulos" ou "grupos"

counts = pd.read_parquet(OUT / f"{KIND}_mensal.parquet",
                         filters=[("id_pessoa", "in", list(STARTS[SCENARIO].index))])
counts["mes"] = pd.to_datetime(counts["mes"])
counts = counts.set_index(["id_pessoa", "mes"]).sort_index()
first = counts.index.get_level_values("id_pessoa").map(STARTS[SCENARIO])
counts = counts[counts.index.get_level_values("mes") >= first]          # só a partir do diagnóstico
COUNT_COLS = list(counts.columns)
print(len(COUNT_COLS), KIND, COUNT_COLS)
```

### B.2 Previsão direta: os atributos na data de corte

As árvores da tarefa 1 preveem **um mês por vez** e usam o mês previsto como variável do seguinte
(recursivo). Com contagens isso não funciona: para prever fevereiro seria preciso saber as contagens
de janeiro, que ainda não aconteceram. Por isso a previsão é **direta**:

- **os atributos são calculados na data de corte**, uma vez: o custo dos últimos meses; de cada
  rótulo, quantos itens o paciente teve nos últimos 3 meses, nos últimos 12 meses e desde o
  diagnóstico; o sexo, o câncer e as comorbidades até o corte;
- **cada linha é (paciente, data de corte, `h`)**, onde `h` é quantos meses à frente se prevê. O alvo
  é o custo do mês corte + `h`. A **idade** e os **meses desde o diagnóstico** entram **no mês
  previsto** (crescem com `h`);
- **o treino usa como datas de corte os 31/dez dos anos anteriores** ao corte (2016, 2017...), com
  os alvos que já aconteceram até o corte.

```python
import numpy as np

WINDOWS = (3, 12)         # contagens nos últimos 3 e 12 meses; e desde o diagnóstico ("total")


def count_windows(cut, pids):
    """1 linha por paciente: de cada coluna de contagem, o nº de itens nos últimos 3 e 12 meses e
    desde o diagnóstico, até o corte (log1p)."""
    last = cut.to_period("M").start_time
    c = counts[(counts.index.get_level_values("mes") <= last) & counts.index.get_level_values("id_pessoa").isin(pids)]
    c_month = c.index.get_level_values("mes")
    out = pd.DataFrame(index=pd.Index(pids, name="id_pessoa"))
    windows = [(f"{w}m", c[c_month > last - pd.DateOffset(months=w)]) for w in WINDOWS] + [("total", c)]
    for name, part in windows:
        n = part.groupby(level="id_pessoa").sum().reindex(index=out.index, columns=COUNT_COLS, fill_value=0)
        out = out.join(np.log1p(n).add_prefix(f"n_{name}_"))
    return out


def origin_features(panel, cut, top, lags=12):
    """1 linha por paciente com MIN_HISTORY meses de série ou mais no corte, só com o que se sabe até
    ele: o custo dos `lags` meses anteriores e a média dos últimos 12 (log1p), as contagens, o sexo, o
    câncer, a idade e os meses desde o diagnóstico NO MÊS DO CORTE e as comorbidades."""
    last = cut.to_period("M").start_time
    cost = history(panel, cut)["custo"].unstack("mes")                 # pacientes x meses (NaN antes do diagnóstico)
    months = lambda n: pd.date_range(end=last, periods=n, freq="MS")
    X = np.log1p(cost.reindex(columns=months(lags)))
    X.columns = [f"custo_lag{k}" for k in range(lags, 0, -1)]         # custo_lag1 = o mês do corte
    X["custo_media_12m"] = np.log1p(cost.reindex(columns=months(12)).mean(axis=1))
    X = X.join(count_windows(cut, X.index))
    p = aux.reindex(X.index)
    X["sexo"] = p["sexo"]
    X[CANCER_COLS] = p[CANCER_COLS]
    X["idade_corte"] = (last - p["data_nascimento"]).dt.days / 365.25
    X["meses_diag_corte"] = cost.notna().sum(axis=1) - 1               # 0 = diagnosticado no mês do corte
    return X.join(comorbidity_features(X.index, cut, top))


def at_month(X, h, target):
    """As linhas de X no mês previsto `target` (h meses depois do corte): + h, o mês do ano, a idade e
    os meses desde o diagnóstico NESSE mês."""
    return (X.drop(columns=["idade_corte", "meses_diag_corte"])
            .assign(h=h, mes_do_ano=target.month, idade=X["idade_corte"] + h / 12,
                    meses_desde_diagnostico=X["meses_diag_corte"] + h))


def train_cuts(cut):
    """As datas de corte do treino: os 31/dez antes do corte."""
    return [pd.Timestamp(f"{y}-12-31") for y in range(DATA_START.year + 1, cut.year)]


def direct_table(panel, cut, horizon, top, lags=12):
    """Linhas de treino: em cada 31/dez antes do corte, os atributos de cada paciente em cada mês à
    frente `h`; alvo = custo do mês (R$). Só entram os meses até o corte."""
    last = cut.to_period("M").start_time
    parts = []
    for origin in train_cuts(cut):
        X = origin_features(panel, origin, top, lags)
        for h in range(1, horizon + 1):
            target = origin.to_period("M").start_time + pd.DateOffset(months=h)
            if target > last:                                          # ainda não aconteceu no corte
                break
            y = panel["custo"].xs(target, level="mes").reindex(X.index)
            parts.append(at_month(X, h, target).assign(alvo=y.to_numpy()))
    return pd.concat(parts)


def fit_direct(model, panel, cut, horizon, top, lags=12):
    """1 modelo para todos os pacientes e todos os meses à frente. Guarda os nomes das colunas."""
    t = direct_table(panel, cut, horizon, top, lags)
    model.fit(t.drop(columns="alvo").to_numpy(dtype=float), t["alvo"].to_numpy())
    model.columns_ = list(t.columns.drop("alvo"))                      # para a importância e o SHAP
    return model


def predict_direct(model, panel, cut, horizon, top, lags=12, X=None):
    """O custo de cada paciente nos `horizon` meses depois do corte, com os atributos do corte (ou com
    um `X` já pronto, usado na permutação). Devolve (id_pessoa, mes, previsto) em R$."""
    X = origin_features(panel, cut, top, lags) if X is None else X
    first = cut.to_period("M").start_time
    parts = []
    for h in range(1, horizon + 1):
        target = first + pd.DateOffset(months=h)
        prev = model.predict(at_month(X, h, target).to_numpy(dtype=float)).clip(min=0)
        parts.append(pd.DataFrame({"id_pessoa": X.index, "mes": target, "previsto": prev}))
    return pd.concat(parts, ignore_index=True)
```

- Colunas (com `lags = 12`): o custo (13), as contagens (nº de colunas × 3: 24 com os grupos, ~111
  com os rótulos), o paciente (4), as comorbidades (11) e o mês previsto (`h`, `mes_do_ano`, `idade`,
  `meses_desde_diagnostico`). O TabPFN aceita até 500.
- No horizonte de 5 anos (corte 31/12/2019), o treino só tem alvos até 3 anos à frente (corte de
  treino em 31/12/2016): olhe o erro por ano do horizonte.
- **Confira:** numa `direct_table`, a `idade` e os `meses_desde_diagnostico` de um paciente crescem
  com `h`; o resto é igual em todas as linhas dele no mesmo corte; nenhum alvo depois do corte.

### B.3 Treinar e prever

```python
from sklearn.base import clone
from lightgbm import LGBMRegressor

train_ids = history(panel, CUTOFF).index.get_level_values("id_pessoa").unique()
TOP = top_comorbidities(train_ids, CUTOFF)
regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1)
model = fit_direct(clone(regressor), panel, CUTOFF, MONTHS, TOP, lags=12)
pred = (predict_direct(model, panel, CUTOFF, MONTHS, TOP, lags=12)
        .assign(modelo="lightgbm", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
pred.to_parquet(f"previsoes_lightgbm_{SCENARIO}_{MONTHS}m_{KIND}.parquet", index=False)

# XGBoost e CatBoost: troque o regressor. TabPFN: fit_direct(SampledTabPFN(), panel, CUTOFF, MONTHS, TOP, lags=12)
```

`pred` já está no formato padrão e entra direto nas seções 4.7 e 4.8 do tutorial 1.

**Timestral com as contagens:** a série de custo do paciente entra com a série de contagens
(covariáveis do passado: não se sabem no futuro) e com o sexo, o câncer, a idade e os meses desde o
diagnóstico (conhecidos também no futuro; sem as comorbidades, como na tarefa dos ICs):

```python
def past_counts(train):
    """As contagens nos mesmos pacientes e meses de `train` (log1p; 0 nos meses sem item; NaN antes do
    diagnóstico): (pacientes, colunas de contagem, meses)."""
    m = train["custo"].unstack("mes").sort_index(axis=1)
    full = counts.reindex(train.index, fill_value=0)
    arr = np.stack([full[c].unstack("mes").reindex(index=m.index, columns=m.columns).to_numpy(np.float32)
                    for c in COUNT_COLS], axis=1)
    return np.log1p(arr)


y_train = history(panel, CUTOFF)
m = y_train["custo"].unstack("mes").sort_index(axis=1)
n_future = len(pd.date_range(m.columns[-1] + pd.offsets.MonthBegin(1), END, freq="MS"))
pred = (timestral_all(y_train, END, known=known_patient(m, n_future), past=past_counts(y_train))
        .assign(modelo="timestral_28m", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
```

### B.4 Validação com Grid Search

Os mesmos `VALIDATION_CUTS`, a mesma grade (`window_length` = `lags`) e a mesma regra de escolha da
tarefa 1. As 10 comorbidades são escolhidas em cada corte de validação:

```python
from sklearn.model_selection import ParameterGrid

mes = panel.index.get_level_values("mes")


def validate_direct(make_model, lags, months=12):
    """Erro médio de uma combinação nos cortes de validação. make_model() devolve um modelo novo."""
    results = []
    for cut in VALIDATION_CUTS:
        end = cut + pd.offsets.MonthEnd(months)
        hist_ids = history(panel, cut).index.get_level_values("id_pessoa").unique()
        top = top_comorbidities(hist_ids, cut)
        model = fit_direct(make_model(), panel, cut, months, top, lags)
        pred = predict_direct(model, panel, cut, months, top, lags)
        ids = set(cohort_at(cut)["id_pessoa"]) & set(hist_ids)
        in_cohort = panel.index.get_level_values("id_pessoa").isin(ids)
        real = panel.loc[(mes > cut) & (mes <= end) & in_cohort, "custo"].groupby("id_pessoa").sum()
        previsto = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
        results.append(metrics(real, previsto))
    return pd.DataFrame(results).mean()


rows = []
for params in ParameterGrid(GRID):
    lags = params["window_length"]
    regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1,
                              **{k: v for k, v in params.items() if k != "window_length"})
    err = validate_direct(lambda: clone(regressor), lags)
    rows.append({**params, "cenario": SCENARIO, "horizonte": "12m", **err})

grid = pd.DataFrame(rows)
grid = (grid.assign(montante_abs=grid["erro_montante_%"].abs())
        .sort_values(["MAE", "montante_abs"]).drop(columns="montante_abs"))
grid.to_csv(f"hiperparametros_lightgbm_{KIND}.csv", index=False)       # a 1ª linha é a escolhida
```

### B.5 Comparação

`metricas_<modelo>_grupos.csv` × `metricas_<modelo>_rotulos.csv` (o efeito do detalhe), e cada um ×
a tarefa 1 (`sentinela`) e × a parte 2 dos ICs (`metricas_<modelo>_paciente_grupo.csv`), no mesmo
modelo, horizonte e recorte:

```python
g = pd.read_csv("metricas_lightgbm_grupos.csv")
r = pd.read_csv("metricas_lightgbm_rotulos.csv")
comp = g.merge(r, on=["modelo", "cenario", "horizonte", "recorte"], suffixes=("_grupos", "_rotulos"))
comp[["modelo", "horizonte", "recorte", "MAE_grupos", "MAE_rotulos", "WAPE_grupos", "WAPE_rotulos"]]
```

### B.6 Quais rótulos mais pesam

**Permutação por grupo de variáveis** (no teste, sem treinar de novo; `real_year` da seção 4.7 do
tutorial 1):

```python
DIRECT_GROUPS = {
    "custo até o corte": lambda c: c.startswith("custo_"),
    "contagens": lambda c: c.startswith(("n_3m_", "n_12m_", "n_total_")),
    "meses desde o diagnóstico": lambda c: c == "meses_diag_corte",
    "idade": lambda c: c == "idade_corte",
    "sexo": lambda c: c == "sexo",
    "tipo de câncer": lambda c: c.startswith("cancer_"),
    "comorbidades": lambda c: c == "n_comorbidades" or c.startswith("comorb_"),
}


def patient_mae(model, X, cut, horizon, real):
    """MAE do custo total do paciente no horizonte, prevendo com os atributos X."""
    pred = predict_direct(model, None, cut, horizon, None, X=X)
    previsto = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
    return (previsto - real).abs().mean()


def permutation_direct(model, cut, horizon, top, real, lags=12, repeats=5, groups=DIRECT_GROUPS):
    """Quanto o MAE do custo total do paciente piora ao embaralhar, entre os pacientes, as colunas de
    cada grupo. Média e desvio de `repeats` embaralhamentos."""
    X = origin_features(panel, cut, top, lags)
    X = X[X.index.isin(real.index)]                                    # só a coorte
    base = patient_mae(model, X, cut, horizon, real)
    rng = np.random.default_rng(SEED)
    rows = []
    for group, belongs in groups.items():
        cols = [c for c in X.columns if belongs(c)]
        for r in range(repeats):
            Xp = X.copy()
            Xp[cols] = X[cols].to_numpy()[rng.permutation(len(X))]
            rows.append({"grupo": group, "aumento_MAE": patient_mae(model, Xp, cut, horizon, real) - base})
    out = pd.DataFrame(rows).groupby("grupo")["aumento_MAE"].agg(["mean", "std"])
    return out.assign(aumento_pct=100 * out["mean"] / base).sort_values("mean", ascending=False)


perm = permutation_direct(model, CUTOFF, MONTHS, TOP, real_year)
# cada rótulo separado (as 3 janelas juntas):
by_label = permutation_direct(model, CUTOFF, MONTHS, TOP, real_year,
                              groups={c: (lambda x, c=c: x in (f"n_3m_{c}", f"n_12m_{c}", f"n_total_{c}"))
                                      for c in COUNT_COLS})
```

**SHAP (árvores):**

```python
import shap

X = origin_features(panel, CUTOFF, TOP, 12)
first = CUTOFF.to_period("M").start_time
rows = pd.concat([at_month(X, h, first + pd.DateOffset(months=h)) for h in range(1, MONTHS + 1)])
sample = rows.sample(min(len(rows), 5000), random_state=SEED)

values = shap.TreeExplainer(model).shap_values(sample.to_numpy(dtype=float))
shap.summary_plot(values, sample.to_numpy(dtype=float), feature_names=model.columns_)
mean_abs = pd.Series(np.abs(values).mean(axis=0), index=model.columns_)
counts_shap = mean_abs[[c for c in mean_abs.index if DIRECT_GROUPS["contagens"](c)]]
print(counts_shap.groupby(lambda c: c.split("_", 2)[2]).sum().sort_values(ascending=False))   # por rótulo
```

Compare com o resultado dos grupos: se o peso de um grupo vem quase todo de um rótulo (por exemplo,
`procedimentos_oncologicos` vindo de `quimioterapia`), o grupo basta; se vem espalhado, o detalhe pode
ajudar.

## Cuidados

- **Nenhuma contagem depois do corte** entra nos atributos: confira o maior mês usado em cada corte.
- Muitos rótulos são raros (poucos pacientes com algum item). As árvores lidam com isso; na
  explicação, olhe também quantos pacientes têm cada rótulo antes de concluir que ele "não pesa".
- `outros_servico_complementar` junta material, medicamento, taxa e diária: costuma ter muitos itens
  e pode dominar a contagem. Vale olhar o SHAP dele separado.
- Com a perda Tweedie, o SHAP sai na escala do log do custo: o sinal e a ordem valem, o valor não é
  em reais.
