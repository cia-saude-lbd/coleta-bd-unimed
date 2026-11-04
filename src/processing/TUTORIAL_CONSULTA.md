# Tutorial: consultar os dados processados e prepará-los para previsão

Este tutorial mostra como **ler** os dois processamentos (clínico e custo) e como **montar os dados
de treino e teste** para a previsão de custo bottom-up (diário → mês → ano). Todo o código usa só
pandas; no fim há o atalho com o pacote `trajectories`, que faz as mesmas leituras.

O passo a passo de consulta, pronto para rodar, também está no notebook
[`src/analysis/04_consulta_trajetorias.ipynb`](../analysis/04_consulta_trajetorias.ipynb).

> **São dados de pacientes.** Rode na **sumatra**, não copie os dados para fora dela e não salve no
> git notebooks com saídas.

---

## 1. Onde estão os dados

```
/data/predicao-clinica/trajetorias/      processamento clínico (sem nenhum valor em R$)
├── pacientes.parquet        1 linha por paciente (grupo, câncer, sentinela, sexo, idade...)
├── eventos/                 1 linha por evento, em 16 arquivos (leia a PASTA)
└── detalhes/                linhas originais das views: pessoa/, drg/, comorbidades/, programas/

/data/predicao-custo/custos/             processamento de custo (base da previsão)
├── pacientes.parquet        os mesmos grupos do clínico + custo_total, n_procedimentos, n_sem_valor
├── procedimentos/           1 linha por item cobrado, com o custo de cada um
├── series/diario/           custo de cada paciente por DIA  (só os dias com procedimento)
├── series/mensal/, anual/   o mesmo por mês e ano (mensal = soma do diário; anual = soma do mensal)
├── series/por_cancer_mensal.parquet, por_cancer_anual.parquet   todos os pacientes de cada câncer
├── detalhes/                pessoa/, drg/, comorbidades/, programas/
└── manifesto.json           regras usadas, competências processadas, totais
```

**Duas regras de ouro** (a base tem centenas de milhões de linhas):

1. `filters=` para ler só os pacientes (ou o período) que interessam;
2. `columns=` para ler só as colunas que vai usar.

Cada paciente está inteiro em **um** dos 16 arquivos (`bucket = id_pessoa % 16`), e os arquivos
estão ordenados por paciente: ler 1 paciente com `filters` é instantâneo.

---

## 2. O que tem em cada tabela (custo)

### `series/diario/` — a base da previsão

| coluna | o que é |
|---|---|
| `id_pessoa` | paciente |
| `dia` | o dia (sem hora) |
| `custo` | **custo total do dia** (R$): soma do custo dos itens com valor. **É o alvo da previsão.** |
| `custo_oncologico` | parte do `custo` que é oncológica (biópsia, anatomopatológico, consulta com oncologista, radioterapia...) |
| `n_procedimentos` | itens cobrados no dia (com e sem valor) |
| `n_sem_valor` | itens do dia sem valor (não entram no `custo`) |

- **Só existem os dias com algum procedimento.** Para séries temporais, complete os outros dias
  com 0 (seção 4.3).
- `series/mensal/` (coluna `mes`, o 1º dia do mês) e `series/anual/` (coluna `ano`) têm as mesmas
  medidas. Elas são a **soma exata** do diário, então servem de "real" para conferir as previsões.

### `procedimentos/` — cada item cobrado

`id_pessoa`, `data`, `cod_prod_med` e `procedimento` (código e descrição), `tipo` (HONORARIO,
SERVICO COMPLEMENTAR, MATERIAL, MEDICAMENTO, TAXA, DIARIA, GABARITO), `custo`, `oncologico`,
`rotulo` (grupo do procedimento), `cid`, `especialidade`, `tipo_atendimento`,
`local_atendimento`, `id_prestador`... É daqui que saem as **principais variáveis da previsão**:
o que o paciente vem fazendo, quanto isso custa e há quanto tempo (seção 4.4). O `custo` dos itens
sem valor é vazio (`NaN`).

> **Limitação importante:** material, medicamento, taxa, diária e gabarito vêm **sem valor** na view
> (só ~41% das cobranças têm valor). O `custo` é, portanto, o custo **conhecido** (sobretudo
> honorários e serviços complementares). Não some nem impute esses itens sem combinar antes.

### `pacientes.parquet` — 1 linha por paciente

| coluna | o que é |
|---|---|
| `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal` | o paciente tem esse câncer (DRG ou CID). Pode ter mais de um. |
| `tipo_cancer` | os mesmos tipos em texto (`"pulmao"`, `"pulmao\|colorretal"`...) |
| `sentinela_data` | data tratada como o diagnóstico: o mais cedo entre o 1º CID de câncer e o 1º evento oncológico |
| `grupo` | `cancer_com_sentinela`, `cancer_sem_sentinela`, `onco_sem_diagnostico`, `sem_sinal_cancer` |
| `sexo`, `data_nascimento`, `idade_no_sentinela` | cadastro |
| `data_inclusao`, `data_exclusao` | entrada e saída do plano |
| `n_comorbidades`, `comorbidades`, `cid_outro_cancer`, `n_internacoes_drg`... | outras características |
| `custo_total`, `n_procedimentos`, `primeiro_procedimento`, `ultimo_procedimento` | **resumo do período inteiro** (ver o alerta de vazamento na seção 4.4) |

O significado de todas as colunas está na dica do cabeçalho das tabelas dos apps e em
`trajectories/domains/cost/interface/dictionary.py`.

---

## 3. Receitas de consulta

```python
import pandas as pd
from pathlib import Path

FOLDER = Path("/data/predicao-clinica/trajetorias")
COST = Path("/data/predicao-custo/custos")

# pacientes (só as colunas necessárias)
patients = pd.read_parquet(FOLDER / "pacientes.parquet",
                           columns=["id_pessoa", "grupo", "tipo_cancer", "sentinela_data", "n_eventos"])

# eventos de 1 paciente
ev = pd.read_parquet(FOLDER / "eventos", filters=[("id_pessoa", "==", 196573)])

# ficha de 1 paciente numa tabela (pessoa, drg, comorbidades ou programas)
drg = pd.read_parquet(FOLDER / "detalhes" / "drg", filters=[("id_pessoa", "==", 196573)])

# eventos de um grupo (ex.: câncer de pulmão), só algumas colunas
ids = patients.loc[(patients["grupo"] == "cancer_com_sentinela")
                   & patients["tipo_cancer"].fillna("").str.contains("pulmao"), "id_pessoa"].tolist()
ev = pd.read_parquet(FOLDER / "eventos", filters=[("id_pessoa", "in", ids)],
                     columns=["id_pessoa", "data", "rotulo", "oncologico"])

# meses em relação ao diagnóstico (-1 = nos 30 dias antes; 0 = do sentinela a 30 dias depois)
ev = ev.merge(patients[["id_pessoa", "sentinela_data"]], on="id_pessoa")
ev["mes_relativo_sentinela"] = ((ev["data"] - ev["sentinela_data"]).dt.days // 30.4375).astype("Int64")

# base inteira: um arquivo por vez (cada paciente está inteiro num só arquivo)
parts = [pd.read_parquet(f, columns=["id_pessoa", "rotulo"]).groupby("rotulo")["id_pessoa"].nunique()
         for f in sorted((FOLDER / "eventos").glob("bucket=*.parquet"))]
patients_per_label = pd.concat(parts).groupby(level=0).sum()

# custo: série diária e procedimentos de 1 paciente
daily = pd.read_parquet(COST / "series" / "diario", filters=[("id_pessoa", "==", 196573)])
proc = pd.read_parquet(COST / "procedimentos", filters=[("id_pessoa", "==", 196573)],
                       columns=["data", "procedimento", "tipo", "custo", "oncologico", "cid"])

# custo de todos os pacientes de cada câncer, por mês (o gráfico "Custo por câncer" do app)
by_cancer = pd.read_parquet(COST / "series" / "por_cancer_mensal.parquet")
```

---

## 4. Preparar os dados para a previsão

A previsão é **bottom-up**: prevê-se o custo de cada paciente **por dia** e soma-se para chegar ao
mês, ao ano, ao câncer e ao total. A informação principal para isso é o **histórico de
procedimentos** de cada paciente até a data de corte (seção 4.4): é o procedimento que dita o custo
futuro. Esta seção monta tudo o que é comum aos modelos. A tarefa completa (modelos, métricas,
relatório) está em [TAREFA_PREVISAO_BOTTOM_UP.md](TAREFA_PREVISAO_BOTTOM_UP.md).

```python
import numpy as np
import pandas as pd
from pathlib import Path

COST = Path("/data/predicao-custo/custos")
CANCERS = ["pulmao", "prostata", "colorretal"]
SEED = 42
```

### 4.1 Até quando vão os dados, e a data de corte

O **corte** é o último dia que o modelo pode ver; tudo depois dele é o futuro a prever.

```python
by_month = pd.read_parquet(COST / "series" / "por_cancer_mensal.parquet")
total = by_month[by_month["cancer"] == "3 cânceres"].set_index("mes")[["custo", "n_pacientes"]]
print(total.tail(8))      # último mês com dado; os últimos caem de repente? (atraso de faturamento)

CUTOFF = pd.Timestamp("2024-12-31")             # último dia visto pelo modelo
END_1M = CUTOFF + pd.offsets.MonthEnd(1)        # 1 mês à frente: o mês seguinte inteiro
END_12M = CUTOFF + pd.offsets.MonthEnd(12)      # 1 ano à frente: os 12 meses seguintes
HISTORY_START = CUTOFF - pd.DateOffset(years=3) + pd.Timedelta(days=1)   # 3 anos de histórico
```

> **Atraso de faturamento:** as contas dos últimos meses da base podem ainda não ter chegado todas.
> Se `total.tail()` mostrar uma queda brusca no fim, não use esses meses como teste: recue o corte.

### 4.2 Coorte: quem entra na previsão

Pacientes com um dos 3 cânceres **já diagnosticados no corte** (sentinela até o corte) e que ainda
estavam no plano no corte. O diagnóstico depois do corte é futuro: usar seria vazamento. Como o
treino usa vários cortes do passado (seção 4.6), a coorte é uma função do corte.

```python
patients = pd.read_parquet(COST / "pacientes.parquet", columns=[
    "id_pessoa", *[f"cancer_{c}" for c in CANCERS], "tipo_cancer", "sentinela_data",
    "sexo", "data_nascimento", "data_exclusao"])
has_cancer = patients[[f"cancer_{c}" for c in CANCERS]].any(axis=1)


def cohort_at(cut):
    """Pacientes com um dos 3 cânceres já diagnosticados no corte e ainda no plano no corte."""
    return patients[has_cancer
                    & (patients["sentinela_data"] <= cut)
                    & ~(patients["data_exclusao"] <= cut)]       # sem data de exclusão = ainda no plano


cohort = cohort_at(CUTOFF)

# câncer de cada paciente, formato longo (quem tem 2 tipos aparece 2 vezes, como no app)
cancer_of = (cohort.melt(id_vars="id_pessoa", value_vars=[f"cancer_{c}" for c in CANCERS], var_name="cancer")
             .query("value")
             .assign(cancer=lambda d: d["cancer"].str.removeprefix("cancer_"))[["id_pessoa", "cancer"]])
print(cancer_of["cancer"].value_counts())
```

Quem saiu do plano **depois** do corte continua na coorte: no momento da previsão não se sabe quem
vai sair, e o custo zero depois da saída é um resultado real. Reporte esses pacientes à parte.

### 4.3 Painel diário completo (os dias sem procedimento valem 0)

```python
def daily_panel(ids, start, end):
    """(id_pessoa, dia) de start a end, todos os dias: dia sem procedimento = 0."""
    s = pd.read_parquet(COST / "series" / "diario",
                        columns=["id_pessoa", "dia", "custo", "custo_oncologico", "n_procedimentos"],
                        filters=[("id_pessoa", "in", list(ids)), ("dia", ">=", start), ("dia", "<=", end)])
    every = pd.MultiIndex.from_product([sorted(set(ids)), pd.date_range(start, end, freq="D")],
                                       names=["id_pessoa", "dia"])
    return s.set_index(["id_pessoa", "dia"]).reindex(every, fill_value=0)


panel = daily_panel(cohort["id_pessoa"], HISTORY_START, END_12M)
day = panel.index.get_level_values("dia")
train = panel[day <= CUTOFF]                       # o que o modelo vê
test_12m = panel[day > CUTOFF]                     # o "real" do horizonte de 1 ano
test_1m = panel[(day > CUTOFF) & (day <= END_1M)]  # o "real" do horizonte de 1 mês

print(f"{panel.shape[0]:,} linhas; {(panel['custo'] == 0).mean():.1%} dos dias sem custo")
```

O painel tem `n_pacientes × n_dias` linhas (ex.: 20 mil pacientes × 4 anos ≈ 29 milhões de linhas,
~1 GB). Se faltar memória, encurte o histórico ou processe os pacientes em lotes (por bucket).

O índice `(id_pessoa, dia)` é o formato de **painel** do sktime: dá para passar `train[["custo"]]`
direto para um forecaster.

### 4.4 Procedimentos: o que dita o custo futuro

O custo de um dia é a soma dos procedimentos feitos nele, e o valor de cada procedimento é
praticamente **fixo pelo código** (na amostra, o mesmo `cod_prod_med` tem sempre o mesmo valor).
Por isso, o que o paciente **vem fazendo** é a principal informação sobre o que ele vai gastar.
Quem está no meio da radioterapia, entre ciclos de quimioterapia ou acabou de operar tem um custo
futuro muito diferente de quem só faz exames de controle, ainda que os dois tenham gastado o mesmo
no último ano.

```python
PROC_COLUMNS = ["id_pessoa", "data", "cod_prod_med", "rotulo", "tipo", "custo", "oncologico"]


def read_procedures(ids, start, end):
    """Procedimentos (1 linha por item cobrado) dos pacientes entre start e end."""
    p = pd.read_parquet(COST / "procedimentos", columns=PROC_COLUMNS,
                        filters=[("id_pessoa", "in", list(ids)), ("data", ">=", start), ("data", "<=", end)])
    return p.assign(dia=p["data"].dt.normalize())


# todos os pacientes com câncer (a coorte muda com o corte), do início do histórico ao corte
proc = read_procedures(patients.loc[has_cancer, "id_pessoa"], HISTORY_START, CUTOFF)

# o código define o valor? (coeficiente de variação do valor por código; ~0 = valor fixo)
price = proc[proc["custo"] > 0].groupby("cod_prod_med")["custo"]
print((price.std() / price.mean()).describe())

# os grupos de procedimento que mais pesam no custo (escolhidos SÓ com o histórico até o corte)
print(proc.groupby("rotulo")["custo"].sum().sort_values(ascending=False).head(20))
GROUPS = proc.groupby("rotulo")["custo"].sum().nlargest(15).index.tolist()
```

- **Grupo** é o `rotulo` (quimioterapia, radioterapia, biópsia, tomografia, consulta,
  internação...). Os demais rótulos viram `"demais"`. Quantos grupos usar é um hiperparâmetro; os
  códigos (`cod_prod_med`) mais caros podem entrar como grupos próprios.
- Os itens **sem valor** (material, medicamento, taxa...) não têm custo, mas **contam**: a
  quantidade deles também diz o que o paciente está fazendo.

O **retrato do paciente no corte**: para cada grupo, quantos procedimentos fez e quanto custaram nos
últimos 30, 90 e 365 dias, e há quantos dias fez o último. O grupo `"total"` é o custo do paciente
inteiro, e `"oncologico"` são os itens oncológicos.

```python
WINDOWS = (30, 90, 365)


def procedure_features(proc, cut, groups=GROUPS, windows=WINDOWS):
    """Procedimentos até o corte -> 1 linha por paciente: n_<janela>_<grupo>, custo_<janela>_<grupo>
    e dias_desde_<grupo> (dias desde o último; max(windows) se não fez na janela mais longa)."""
    p = proc[(proc["dia"] <= cut) & (proc["dia"] > cut - pd.Timedelta(days=max(windows)))]
    p = p.assign(dias_atras=(cut - p["dia"]).dt.days,
                 grupo=p["rotulo"].where(p["rotulo"].isin(groups), "demais"))
    long = pd.concat([p, p.assign(grupo="total"), p[p["oncologico"]].assign(grupo="oncologico")])
    parts = {}
    for w in windows:
        g = long[long["dias_atras"] < w].groupby(["id_pessoa", "grupo"])
        parts[f"n_{w}d"] = g.size().unstack()
        parts[f"custo_{w}d"] = g["custo"].sum().unstack()
    parts["dias_desde"] = long.groupby(["id_pessoa", "grupo"])["dias_atras"].min().unstack()
    names = [*groups, "demais", "total", "oncologico"]            # as mesmas colunas em todo corte
    feats = pd.concat({k: v.reindex(columns=names) for k, v in parts.items()}, axis=1)
    feats.columns = [f"{k}_{g}" for k, g in feats.columns]
    return feats


procedure_features(proc, CUTOFF).filter(like="quimioterapia").head()
```

**Sem vazamento:** `proc` só vai até o corte, e `procedure_features` ainda filtra `dia <= cut`. Na
validação e no backtesting, cada corte vê só os procedimentos até ele.

### 4.5 Outras variáveis, e o que vaza o futuro

**Só pode entrar o que se sabia no dia do corte.** Cuidado com as colunas de `pacientes.parquet`
que resumem o período inteiro:

| coluna | problema | o que fazer |
|---|---|---|
| `custo_total`, `n_procedimentos`, `n_sem_valor`, `n_dias_com_procedimento` | incluem o futuro | usar `procedure_features` (até o corte) |
| `ultimo_procedimento`, `primeiro_onco_*` | podem ser depois do corte | idem (`dias_desde_*`) |
| `sentinela_data`, `cid_*_data` | podem ser depois do corte | a coorte já exige sentinela ≤ corte |
| `n_comorbidades`, `comorbidades` | comorbidades com data depois do corte | recontar em `detalhes/comorbidades` com `data <= corte` |
| `data_exclusao` | é futuro se for depois do corte | não usar como variável |

Do paciente entram idade no corte, sexo, tipo de câncer e dias desde a sentinela. Do **dia
previsto** entram as variáveis conhecidas antes de acontecer: dia da semana, mês, feriado e
quantos dias depois do corte ele está.

### 4.6 Tabela de treino: o retrato no corte → o custo de cada dia seguinte

Os procedimentos do futuro não são conhecidos, então o modelo não pode usá-los dia a dia. Ele
recebe o **retrato no corte** e a **distância** até o dia previsto (`h`), e prevê o custo daquele
dia (previsão **direta**, sem recursão):

```
corte c ── retrato: procedimentos e custo até c, dados do paciente ──┐
                                                                     ├──▶ custo do dia c + h
dia c + h ── h (1 a 365), dia da semana, mês, dias desde a sentinela ┘
```

O modelo aprende, por exemplo, que "quem fez 15 sessões de radioterapia nos últimos 30 dias ainda
tem custo alto nos próximos 10 a 20 dias e depois cai", ou que "quem está em quimioterapia tem
custo de novo a cada ~21 dias".

```python
def snapshot(cut, ids):
    """Retrato de cada paciente no corte: procedimentos até o corte + dados do paciente."""
    f = procedure_features(proc, cut).reindex(ids)
    f = f.fillna({c: max(WINDOWS) if c.startswith("dias_desde") else 0 for c in f.columns})
    pat = patients.set_index("id_pessoa").loc[ids]
    f["idade_no_corte"] = (cut - pat["data_nascimento"]).dt.days / 365.25
    f["sexo_m"] = pat["sexo"].map({"F": 0.0, "M": 1.0}).astype(float)
    f["dias_desde_sentinela_no_corte"] = (cut - pat["sentinela_data"]).dt.days
    for c in CANCERS:
        f[f"cancer_{c}"] = pat[f"cancer_{c}"].astype(float)
    return f


def direct_rows(cut, end, ids):
    """1 linha por paciente × dia de (cut, end]: o retrato no corte + h + calendário do dia."""
    snap = snapshot(cut, ids)
    days = pd.date_range(cut + pd.Timedelta(days=1), end, freq="D")
    idx = pd.MultiIndex.from_product([snap.index, days], names=["id_pessoa", "dia"])
    X = snap.reindex(idx.get_level_values("id_pessoa")).set_axis(idx).astype("float32")
    d = idx.get_level_values("dia")
    X["h"] = (d - cut).days
    X["dia_semana"] = d.dayofweek
    X["mes"] = d.month
    X["dias_desde_sentinela"] = X["dias_desde_sentinela_no_corte"] + X["h"]
    return X
```

**Treino com vários cortes do passado.** Cada corte de treino dá um retrato e o custo real dos dias
seguintes. O alvo de **todo** corte de treino precisa terminar até o `CUTOFF`: depois dele é o teste.

```python
ZERO_FRAC = 0.1          # fração dos dias sem custo mantida no treino (hiperparâmetro)
rng = np.random.default_rng(SEED)


def training_table(cuts, months):
    """Linhas (retrato no corte, dia seguinte) de vários cortes; alvo = custo do dia em R$.
    Mantém todos os dias com custo e ZERO_FRAC dos dias sem custo, com peso 1/ZERO_FRAC."""
    parts = []
    for cut in cuts:
        end = cut + pd.offsets.MonthEnd(months)
        assert end <= CUTOFF, "o alvo do treino não pode passar do corte"
        ids = cohort_at(cut)["id_pessoa"]
        X = direct_rows(cut, end, ids)
        y = daily_panel(ids, cut + pd.Timedelta(days=1), end)["custo"].reindex(X.index, fill_value=0)
        keep = (y > 0) | (rng.random(len(y)) < ZERO_FRAC)
        parts.append(X[keep].assign(custo=y[keep], peso=np.where(y[keep] > 0, 1.0, 1 / ZERO_FRAC),
                                    corte=cut))
    return pd.concat(parts)


cuts_1m = pd.date_range(end=CUTOFF - pd.offsets.MonthEnd(1), periods=12, freq="ME")    # 12 fins de mês
cuts_12m = pd.date_range(end=CUTOFF - pd.offsets.MonthEnd(12), periods=4, freq="QE")   # 4 trimestres
train_1m = training_table(cuts_1m, 1)          # para o modelo de 1 mês à frente
train_12m = training_table(cuts_12m, 12)       # para o modelo de 1 ano à frente

FEATURES = [c for c in train_1m.columns if c not in ("custo", "peso", "corte")]
X_test_1m = direct_rows(CUTOFF, END_1M, cohort["id_pessoa"])[FEATURES]
X_test_12m = direct_rows(CUTOFF, END_12M, cohort["id_pessoa"])[FEATURES]
```

- O 1º corte de treino precisa de 1 ano de procedimentos antes dele (`max(WINDOWS)`): com
  `HISTORY_START` 3 anos antes do `CUTOFF`, os cortes acima cabem.
- **Memória:** cada corte gera `pacientes × dias` linhas, com ~130 variáveis. Por isso o treino
  guarda só uma fração dos dias sem custo (com o peso que compensa) e as variáveis em `float32`. Se
  ainda não couber, use menos grupos ou uma amostra fixa de pacientes (`SEED`). O teste
  (`X_test_*`) não é amostrado.
- `sexo_m` e `idade_no_corte` ficam vazios (`NaN`) quando o cadastro não tem o dado. LightGBM,
  XGBoost e CatBoost aceitam `NaN`; para o Extra Trees, preencha antes (ex.: com a mediana do treino).
- O modelo é qualquer regressor com `sample_weight`:
  `model.fit(train_1m[FEATURES], train_1m["custo"], sample_weight=train_1m["peso"])`.

### 4.7 Formato padrão das previsões

Todos os modelos gravam as previsões **no mesmo formato**, para que a comparação, as métricas e a
interface usem o mesmo código:

| coluna | exemplo |
|---|---|
| `id_pessoa` | 196573 |
| `dia` | 2025-01-01 |
| `previsto` | custo previsto no dia (R$, **na escala original**, ≥ 0) |
| `modelo` | `"lightgbm_global"` |
| `corte` | 2024-12-31 |
| `horizonte` | `"1m"` ou `"12m"` |

```python
# exemplo: baseline "média diária dos últimos 90 dias", repetida em todo o horizonte
last_90 = train[train.index.get_level_values("dia") > CUTOFF - pd.Timedelta(days=90)]
mean_90 = last_90["custo"].groupby("id_pessoa").mean()
pred = test_12m[[]].reset_index()
pred["previsto"] = pred["id_pessoa"].map(mean_90).fillna(0)
pred = pred.assign(modelo="media_90d", corte=CUTOFF, horizonte="12m")
pred.to_parquet("previsoes_media_90d_2024-12-31.parquet", index=False)
```

### 4.8 Bottom-up: do dia ao mês, ao ano e ao câncer

```python
def by_period(daily, value, period=None):
    """Soma diária -> por paciente e mês (period="M") ou no horizonte inteiro (period=None)."""
    d = daily.reset_index() if "dia" not in daily.columns else daily
    keys = ["id_pessoa"] + ([d["dia"].dt.to_period(period).dt.start_time.rename("mes")] if period else [])
    return d.groupby(keys)[value].sum()


real_month = by_period(test_12m, "custo", "M")                       # paciente x mês
pred_month = by_period(pred, "previsto", "M").reindex(real_month.index, fill_value=0)
real_year = by_period(test_12m, "custo")                             # paciente: total dos 12 meses
pred_year = by_period(pred, "previsto").reindex(real_year.index, fill_value=0)

# por câncer e mês (montante): quem tem 2 tipos entra nos 2
month = (pd.DataFrame({"real": real_month, "previsto": pred_month}).reset_index()
         .merge(cancer_of, on="id_pessoa"))
cancer_month = month.groupby(["cancer", "mes"])[["real", "previsto"]].sum()
```

### 4.9 Métricas

```python
def metrics(real, pred):
    """Na escala original (R$). WAPE e erro de montante funcionam com zeros (o MAPE não)."""
    e = pred - real
    return pd.Series({
        "MAE": e.abs().mean(),
        "MSE": (e ** 2).mean(),
        "RMSE": np.sqrt((e ** 2).mean()),
        "R2": 1 - (e ** 2).sum() / ((real - real.mean()) ** 2).sum(),
        "WAPE": e.abs().sum() / real.sum(),                  # erro absoluto / custo real total
        "erro_montante_%": 100 * e.sum() / real.sum(),       # > 0 = previu a mais
    })


metrics(real_year, pred_year)                                   # paciente, 1 ano à frente
year = pd.DataFrame({"real": real_year, "previsto": pred_year}).reset_index().merge(cancer_of, on="id_pessoa")
year.groupby("cancer").apply(lambda g: metrics(g["real"], g["previsto"]), include_groups=False)
```

### 4.10 Gráfico de linha: custo total por câncer, real × previsto

O mesmo gráfico da aba **Custo por câncer** do app, com o histórico, o real do horizonte (linha
contínua) e a previsão (tracejada).

```python
import plotly.graph_objects as go

hist_month = (by_period(train, "custo", "M").reset_index().merge(cancer_of, on="id_pessoa")
              .groupby(["cancer", "mes"])["custo"].sum())
fig = go.Figure()
for cancer in cancer_month.index.unique("cancer"):
    h, t = hist_month.loc[cancer], cancer_month.loc[cancer]
    fig.add_trace(go.Scatter(x=[*h.index, *t.index], y=[*h, *t["real"]], name=f"{cancer} (real)",
                             mode="lines+markers"))
    fig.add_trace(go.Scatter(x=t.index, y=t["previsto"], name=f"{cancer} (previsto)",
                             mode="lines+markers", line=dict(dash="dash")))
fig.add_vline(x=CUTOFF, line_dash="dot", line_color="gray")
fig.update_layout(yaxis_title="custo total por mês (R$)", hovermode="x unified", height=450)
fig.show()
```

---

## 5. Atalho: o pacote `trajectories`

As mesmas leituras existem prontas no pacote que os apps usam (kernel do `.venv` do projeto,
`poetry install --with analysis`):

```python
from trajectories.core.query.repository import TrajectoryRepository
repo = TrajectoryRepository(FOLDER)
repo.patients()                       # pacientes.parquet
repo.patient_items(196573)            # eventos de 1 paciente
repo.trajectory(196573).relative_items()   # eventos + mes_relativo_sentinela
repo.detail("drg", 196573)            # ficha de uma tabela
repo.cohort("cancer_com_sentinela", "pulmao")       # ids de um grupo
repo.items_of(ids, columns=[...])     # eventos de um grupo

from trajectories.domains.cost.query.repository import CostRepository
cost = CostRepository(COST)
cost.cost_series(196573, "day")       # custo do paciente por dia (dias vazios = 0); "month", "year"
cost.trajectory(196573).cost_figure("month")   # o gráfico de barras do app
cost.cost_by_cancer("month")          # custo de todos os pacientes de cada câncer, por mês
cost.cancer_summary()                 # pacientes e custo de cada câncer no período inteiro
```

## 6. Mais

- **O que significa cada coluna:** dica no cabeçalho das tabelas dos apps, ou
  `trajectories/domains/clinical/interface/dictionary.py` e `trajectories/domains/cost/interface/dictionary.py`.
- **Como os grupos e o tipo de câncer são definidos:** aba **Introdução** dos apps.
- **Ver um paciente:** `python src/processing/main.py cost app` (aba Paciente: custo por dia, mês e ano).
