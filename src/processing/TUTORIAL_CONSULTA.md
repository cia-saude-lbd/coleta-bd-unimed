# Tutorial: consultar os dados processados e prepará-los para previsão

Este tutorial mostra como **ler** os dois processamentos (clínico e custo) e como **montar os dados
de treino e teste** para a previsão do custo mensal de cada paciente (mês → ano → câncer). Todo o código usa só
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

### `series/diario/`, `series/mensal/`, `series/anual/` — custo por período

| coluna | o que é |
|---|---|
| `id_pessoa` | paciente |
| `dia` | o dia (sem hora) |
| `custo` | **custo total do dia** (R$): soma do custo dos itens com valor. No mensal, **é o alvo da previsão.** |
| `custo_oncologico` | parte do `custo` que é oncológica (biópsia, anatomopatológico, consulta com oncologista, radioterapia...) |
| `n_procedimentos` | itens cobrados no dia (com e sem valor) |
| `n_sem_valor` | itens do dia sem valor (não entram no `custo`) |

- `series/mensal/` (coluna `mes`, o 1º dia do mês) e `series/anual/` (coluna `ano`) têm as mesmas
  medidas. São a **soma exata** do diário. **A previsão usa o mensal.**
- **Só existem os períodos com algum procedimento.** Para séries temporais, complete os outros
  com 0 (seção 4.4).

### `procedimentos/` — cada item cobrado

`id_pessoa`, `data`, `cod_prod_med` e `procedimento` (código e descrição), `tipo` (HONORARIO,
SERVICO COMPLEMENTAR, MATERIAL, MEDICAMENTO, TAXA, DIARIA, GABARITO), `custo`, `oncologico`,
`rotulo` (grupo do procedimento), `cid`, `especialidade`, `tipo_atendimento`,
`local_atendimento`, `id_prestador`... O `custo` dos itens sem valor é vazio (`NaN`). A previsão
da tarefa 1 não usa os procedimentos, só o custo mensal; a continuação (seção 6) usa o `rotulo` e o
`custo` para montar uma série por paciente e grupo de procedimento.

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
| `custo_total`, `n_procedimentos`, `primeiro_procedimento`, `ultimo_procedimento` | **resumo do período inteiro**: não entram como variável (seção 4.5) |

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

A pergunta de pesquisa (PP1) é: **dado o diagnóstico de câncer de pulmão, próstata e colorretal,
qual é o custo total projetado para o paciente no próximo ano e em horizontes mais longos (3 a 5
anos)?** A previsão é do **custo mensal de cada paciente**, usando **só o custo e a data**: cada
paciente é uma série temporal (custo × mês), e o modelo vê a série até a data de corte e prevê os
meses seguintes. O custo do paciente em cada ano e no horizonte inteiro (1, 3 ou 5 anos), o de
cada câncer e o total são a **soma** dos meses previstos (bottom-up). Esta seção monta tudo o que é comum aos modelos. A tarefa completa (modelos, métricas,
relatório) está em [TAREFA_PREVISAO_BOTTOM_UP.md](TAREFA_PREVISAO_BOTTOM_UP.md).

Há **dois cenários de histórico**, com o mesmo período a prever:

| cenário | a série de cada paciente começa | o que se quer ver |
|---|---|---|
| `plano` | quando ele entrou no plano (ou jan/2015, início dos dados): **todos os dados do paciente** | histórico longo, com anos antes do câncer |
| `sentinela` | no mês da sentinela (o diagnóstico, o primeiro vestígio de câncer): **só a partir do diagnóstico** | histórico curto, só a fase do câncer |

```python
import numpy as np
import pandas as pd
from pathlib import Path

COST = Path("/data/predicao-custo/custos")
CANCERS = ["pulmao", "prostata", "colorretal"]
SEED = 42
DATA_START = pd.Timestamp("2015-01-01")         # início dos dados (manifesto.json: config.data_inicio)
DATA_END = pd.Timestamp("2025-06-30")           # fim dos dados: eles acabam no meio de 2025
MIN_HISTORY = 24                                # meses mínimos de série: as mais curtas ficam de fora
```

### 4.1 Até quando vão os dados, e a data de corte

O **corte** é o último dia que o modelo pode ver; tudo depois dele é o futuro a prever.

`series/por_cancer_mensal.parquet` tem o custo somado de **todos** os pacientes de cada câncer, mês a
mês (o gráfico "Custo por câncer" da interface). Serve para a análise descritiva e para ver até
onde vão os dados; não serve de "real" das previsões, que é medido só na coorte.

```python
by_month = pd.read_parquet(COST / "series" / "por_cancer_mensal.parquet")
total = by_month[by_month["cancer"] == "3 cânceres"].set_index("mes")[["custo", "n_pacientes"]]
print(total.tail(8))      # o último mês com dado (jun/2025)

MONTHS = 12                                     # horizonte: 12, 36 ou 60 meses (6 no teste extra)
CUTOFF = pd.Timestamp("2023-12-31")             # último dia visto pelo modelo (sempre 31/dez)
END = CUTOFF + pd.offsets.MonthEnd(MONTHS)      # último mês previsto
```

A base vai de **jan/2015 a jun/2025: os dados acabam no meio de 2025** (só existem jan a jun/2025).
Por isso **2025 é usado só como teste**, nunca no treino. Cada horizonte tem o seu corte, para que os meses a prever existam na base:

| horizonte | corte de teste | prevê |
|---|---|---|
| 12 meses (próximo ano) | 31/12/2023 | 2024 |
| 36 meses (3 anos) | 31/12/2021 | 2022 a 2024 |
| 60 meses (5 anos) | 31/12/2019 | 2020 a 2024 |
| 6 meses (teste extra) | 31/12/2024 | jan a jun/2025 |

Como o corte é sempre 31/dez, o "ano 1" do horizonte é o ano civil seguinte ao corte.

> **2025 só no teste extra:** a base só tem até jun/2025. Um ano incompleto não serve para treinar,
> mas os 6 meses servem para testar: `CUTOFF = 31/12/2024` e `MONTHS = 6`.

### 4.2 Coorte: quem entra na previsão

Pacientes com um dos 3 cânceres **já diagnosticados no corte** (sentinela até o corte) e que
**continuam no plano até o fim dos dados (30/06/2025)**. O diagnóstico depois do corte é futuro:
usar seria vazamento. A coorte (o grupo de pacientes que entra na previsão) é onde o erro é
medido. Além disso, a **série do paciente no cenário** precisa ter pelo menos `MIN_HISTORY` (24)
meses até o corte: no `sentinela`, 24 meses desde o diagnóstico; no `plano`, 24 meses desde a
entrada no plano. Por isso a coorte do `plano` pode ter mais pacientes (diagnosticados há pouco, mas
com tempo de plano), e a comparação entre os cenários usa os pacientes das duas coortes.

**Treino × coorte.** No cenário `plano`, o treino usa **todos os pacientes com câncer** que continuam
no plano, com todo o histórico até o corte, inclusive quem só vai ser diagnosticado depois do corte.
No `sentinela`, o treino só começa na sentinela, então esses pacientes ainda não têm meses de
treino. O erro é sempre medido só na coorte, nos dois cenários.

> **Só quem continua no plano.** Queremos prever o custo de quem continua gerando custo para a
> Unimed. Quem saiu do plano (mudou de plano, cancelou ou faleceu) passa a ter custo zero de
> repente e atrapalharia a previsão; por isso fica fora do treino e do teste. A regra usa a data de
> saída do plano, e não "teve procedimento em 2025": escolher pacientes pelo custo do período de
> teste deixaria o resultado melhor do que é.

```python
patients = pd.read_parquet(COST / "pacientes.parquet", columns=[
    "id_pessoa", *[f"cancer_{c}" for c in CANCERS], "tipo_cancer", "sentinela_data",
    "data_inclusao", "data_exclusao", "primeiro_procedimento"])
has_cancer = patients[[f"cancer_{c}" for c in CANCERS]].any(axis=1)


def cohort_at(cut):
    """Pacientes com um dos 3 cânceres já diagnosticados no corte e que continuam no plano até o fim
    dos dados (jun/2025). O mínimo de MIN_HISTORY meses de série é aplicado por cenário (seção 4.4)."""
    return patients[has_cancer
                    & (patients["sentinela_data"] <= cut)
                    & ~(patients["data_exclusao"] <= DATA_END)]  # sem data de saída = continua no plano


cohort = cohort_at(CUTOFF)                       # diagnosticados no corte (antes do mínimo de meses)

# quem tem séries montadas: todos os pacientes com câncer e sentinela que continuam no plano.
# No treino de cada corte, o `plano` usa todos eles; o `sentinela` só tem meses a partir da sentinela.
active = patients[has_cancer & patients["sentinela_data"].notna() & ~(patients["data_exclusao"] <= DATA_END)]

# câncer de cada paciente, formato longo (quem tem 2 tipos aparece 2 vezes, como no app)
cancer_of = (cohort.melt(id_vars="id_pessoa", value_vars=[f"cancer_{c}" for c in CANCERS], var_name="cancer")
             .query("value")
             .assign(cancer=lambda d: d["cancer"].str.removeprefix("cancer_"))[["id_pessoa", "cancer"]])
print(cancer_of["cancer"].value_counts())
```

Quantos ficam de fora por terem saído do plano (vai para o documento de resultados):

```python
diagnosed = patients[has_cancer & (patients["sentinela_data"] <= CUTOFF)]
left = (diagnosed["data_exclusao"] <= DATA_END).sum()
print(f"{left:,} de {len(diagnosed):,} diagnosticados até o corte saíram do plano e ficam de fora")
```

### 4.3 O início da série em cada cenário

```python
month = lambda d: d.dt.to_period("M").dt.start_time              # data -> 1º dia do mês

c = active.set_index("id_pessoa")
sentinel_month = month(c["sentinela_data"])
plan_month = month(c["data_inclusao"]).clip(lower=DATA_START)
STARTS = {
    # entrada no plano; sem a data, o 1º procedimento; nunca depois da sentinela
    "plano": pd.concat([plan_month, month(c["primeiro_procedimento"]), sentinel_month], axis=1).min(axis=1),
    "sentinela": sentinel_month,
}
```

- `data_inclusao` pode faltar ou vir depois da sentinela (cadastro com mais de uma carteirinha).
  Por isso o início do `plano` é o mais cedo entre a entrada no plano, o 1º procedimento e a
  sentinela.
- Séries com menos de `MIN_HISTORY` (24) meses até o corte ficam fora do treino e da coorte do
  cenário (seção 4.4): não há séries curtas demais.
- Quem só é diagnosticado depois do corte tem meses de treino no `plano` (antes do corte), mas não
  no `sentinela` (a série dele começa depois do corte).

### 4.4 Painel mensal completo (os meses sem procedimento valem 0)

```python
def monthly_panel(starts, end):
    """(id_pessoa, mes): de cada início até `end`, todos os meses; mês sem procedimento = 0."""
    s = pd.read_parquet(COST / "series" / "mensal", columns=["id_pessoa", "mes", "custo"],
                        filters=[("id_pessoa", "in", list(starts.index)), ("mes", "<=", end)])
    every = pd.MultiIndex.from_tuples(
        [(pid, m) for pid, start in starts.items() for m in pd.date_range(start, end, freq="MS")],
        names=["id_pessoa", "mes"])
    return s.set_index(["id_pessoa", "mes"])["custo"].reindex(every, fill_value=0).to_frame()


def history(panel, cut):
    """Os meses até o corte, só das séries com pelo menos MIN_HISTORY meses (as curtas ficam de fora)."""
    h = panel[panel.index.get_level_values("mes") <= cut]
    n_months = h.groupby(level="id_pessoa")["custo"].transform("size")
    return h[n_months >= MIN_HISTORY]


panels = {name: monthly_panel(starts, END) for name, starts in STARTS.items()}
train = {name: history(p, CUTOFF) for name, p in panels.items()}

# coorte de cada cenário: diagnosticados no corte com série de pelo menos MIN_HISTORY meses nele
cohorts = {name: set(cohort["id_pessoa"]) & set(t.index.get_level_values("id_pessoa")) for name, t in train.items()}
common = cohorts["plano"] & cohorts["sentinela"]          # para comparar os dois cenários

# o "real" do horizonte: os meses depois do corte, dos pacientes da coorte do `plano` (que contém a
# do `sentinela`); ao medir o erro de um cenário, filtrem pela coorte dele (seção 4.7)
after = panels["plano"].index.get_level_values("mes") > CUTOFF
in_cohort = panels["plano"].index.get_level_values("id_pessoa").isin(cohorts["plano"])
test = panels["plano"][after & in_cohort]

for name, t in train.items():
    n = t.groupby("id_pessoa").size()
    print(f"{name}: {len(n):,} pacientes no treino; meses de histórico: mediana {n.median():.0f}, "
          f"mínimo {n.min()}, máximo {n.max()}; {(n < 12).mean():.0%} com menos de 12 meses")
print(f"coorte: plano {len(cohorts['plano']):,}, sentinela {len(cohorts['sentinela']):,}, "
      f"nas duas {len(common):,} pacientes")
```

O índice `(id_pessoa, mes)` é o formato de **painel** do sktime: dá para passar `train["plano"]`
direto para um forecaster. As séries têm tamanhos diferentes (cada uma começa num mês).

### 4.5 Variáveis: só o custo e a data

Nesta tarefa, **nada além do custo e da data** entra no modelo. Do custo, só os meses **até o
corte**; da data, o que se sabe antes de o mês acontecer:

| variável | de onde vem |
|---|---|
| custo dos meses anteriores (lags), médias dos últimos 3/6/12 meses | a própria série, até o corte |
| mês do ano (1 a 12) | a data do mês previsto |
| meses desde o início da série | a data: no cenário `sentinela`, é o tempo desde o diagnóstico |

As colunas de `pacientes.parquet` (`custo_total`, `n_procedimentos`, comorbidades...) **não
entram**. Muitas resumem o período inteiro e vazariam o futuro.

### 4.6 Formato padrão das previsões

Todos os modelos gravam as previsões **no mesmo formato**, para que a comparação, as métricas e a
interface usem o mesmo código:

| coluna | exemplo |
|---|---|
| `id_pessoa` | 196573 |
| `mes` | 2024-01-01 (1º dia do mês) |
| `previsto` | custo previsto no mês (R$, **na escala original**, ≥ 0) |
| `modelo` | `"lightgbm_global"` |
| `cenario` | `"plano"` ou `"sentinela"` |
| `corte` | 2023-12-31 |
| `horizonte` | `"12m"`, `"36m"` ou `"60m"` |

```python
# exemplo: baseline "média mensal dos últimos 12 meses", repetida em todo o horizonte
def mean_last(history, months):
    recent = history[history.index.get_level_values("mes") > CUTOFF - pd.DateOffset(months=months)]
    return recent["custo"].groupby("id_pessoa").mean()


pred = test[[]].reset_index()
pred["previsto"] = pred["id_pessoa"].map(mean_last(train["plano"], 12)).fillna(0)
pred = pred.assign(modelo="media_12m", cenario="plano", corte=CUTOFF, horizonte=f"{MONTHS}m")
pred.to_parquet(f"previsoes_media_12m_plano_{MONTHS}m_{CUTOFF:%Y-%m-%d}.parquet", index=False)
```

### 4.7 Bottom-up: do mês ao ano, ao horizonte e ao câncer

```python
real_month = test["custo"]                                                 # paciente x mês
# comparação 1: a coorte inteira do cenário da previsão (no `sentinela` ela é menor)
# comparação 2: troquem `cohorts[...]` por `common` (só os pacientes das duas coortes)
real_month = real_month[real_month.index.get_level_values("id_pessoa").isin(cohorts[pred["cenario"].iloc[0]])]
pred_month = pred.set_index(["id_pessoa", "mes"])["previsto"].reindex(real_month.index, fill_value=0)

# paciente x ano do horizonte (1 = o ano seguinte ao corte, ..., 5)
year_n = real_month.index.get_level_values("mes").year - CUTOFF.year
real_by_year = real_month.groupby(["id_pessoa", year_n.rename("ano_horizonte")]).sum()
pred_by_year = pred_month.groupby(["id_pessoa", year_n.rename("ano_horizonte")]).sum()

# paciente: o custo total no horizonte inteiro (a resposta da PP1)
real_year = real_month.groupby("id_pessoa").sum()
pred_year = pred_month.groupby("id_pessoa").sum()

# por câncer e mês (montante): quem tem 2 tipos entra nos 2
month_tab = (pd.DataFrame({"real": real_month, "previsto": pred_month}).reset_index()
             .merge(cancer_of, on="id_pessoa"))
cancer_month = month_tab.groupby(["cancer", "mes"])[["real", "previsto"]].sum()
```

### 4.8 Métricas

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


metrics(real_month, pred_month)                                 # paciente-mês
metrics(real_year, pred_year)                                   # paciente: total do horizonte (1, 3 ou 5 anos)

# como o erro cresce com a distância: uma linha por ano do horizonte
pd.DataFrame({"real": real_by_year, "previsto": pred_by_year}).groupby("ano_horizonte")     .apply(lambda g: metrics(g["real"], g["previsto"]), include_groups=False)
year = pd.DataFrame({"real": real_year, "previsto": pred_year}).reset_index().merge(cancer_of, on="id_pessoa")
year.groupby("cancer").apply(lambda g: metrics(g["real"], g["previsto"]), include_groups=False)

# pelo tamanho do histórico (o ponto central da comparação entre os cenários)
length = train["sentinela"].groupby("id_pessoa").size()
band = pd.cut(length, [0, 35, 59, np.inf], labels=["24-35", "36-59", "60+"])
year.assign(meses_desde_sentinela=year["id_pessoa"].map(band)).groupby("meses_desde_sentinela", observed=True) \
    .apply(lambda g: metrics(g["real"], g["previsto"]), include_groups=False)
```

### 4.9 Gráfico de linha: custo total por câncer, real × previsto

O mesmo gráfico da aba **Custo por câncer** do app, com o histórico, o real do horizonte (linha
contínua) e a previsão (tracejada).

```python
import plotly.graph_objects as go

hist_month = (train["plano"]["custo"].reset_index().merge(cancer_of, on="id_pessoa")
              .groupby(["cancer", "mes"])["custo"].sum())
fig = go.Figure()
for cancer in cancer_month.index.unique("cancer"):
    h, t = hist_month.loc[cancer], cancer_month.loc[cancer]
    fig.add_trace(go.Scatter(x=[*h.index, *t.index], y=[*h, *t["real"]], name=f"{cancer} (real)",
                             mode="lines+markers"))
    fig.add_trace(go.Scatter(x=t.index, y=t["previsto"], name=f"{cancer} (previsto)",
                             mode="lines+markers", line=dict(dash="dash")))
fig.add_vline(x=CUTOFF, line_dash="dot", line_color="gray")
fig.update_layout(yaxis_title="custo total por mês (R$)", hovermode="x unified", height=450,
                  separators=",.")                      # números no padrão brasileiro
fig.show()
```

O histórico do gráfico vem do cenário `plano`, que tem os meses antes do diagnóstico. No
`sentinela`, cada paciente só entra na soma a partir do diagnóstico.

---

## 5. Código de apoio dos modelos

Ponto de partida para a tarefa de previsão (ajustem e validem vocês). Usa o preparo da seção 4:
`train`, `test`, `cohort_at`, `mean_last`, `metrics`, `CUTOFF`, `END` e `MONTHS`.

```python
SCENARIO = "sentinela"          # rode tudo para "plano" e para "sentinela"
y_train = train[SCENARIO]
```

### 5.1 Baselines e modelos de séries temporais com sktime

O painel `(id_pessoa, mes)` já está no formato de painel do sktime: cada forecaster é ajustado em
cada paciente automaticamente.

```python
from sktime.forecasting.base import ForecastingHorizon
from sktime.forecasting.naive import NaiveForecaster

fh = ForecastingHorizon(pd.date_range(CUTOFF + pd.Timedelta(days=1), END, freq="MS"), is_relative=False)


def to_standard(y_pred, model, horizon):
    """Saída do sktime -> formato padrão (id_pessoa, mes, previsto, modelo, cenario, corte, horizonte)."""
    out = y_pred.rename(columns={"custo": "previsto"}).reset_index()
    return out.assign(previsto=out["previsto"].clip(lower=0), modelo=model, cenario=SCENARIO,
                      corte=CUTOFF, horizonte=horizon)


baselines = {
    "media_12m": NaiveForecaster(strategy="mean", window_length=12),
    "ano_anterior": NaiveForecaster(strategy="last", sp=12),      # os 12 últimos meses repetidos
}
preds = [to_standard(f.fit(y_train).predict(fh), name, f"{MONTHS}m") for name, f in baselines.items()]
```

Os modelos de séries temporais (um por paciente) usam a mesma `to_standard`:

```python
from sktime.forecasting.ets import AutoETS
from sktime.forecasting.statsforecast import StatsForecastAutoARIMA

models = {
    "autoets": AutoETS(auto=True, additive_only=True),      # aditivo: a série tem zeros
    "autoarima": StatsForecastAutoARIMA(sp=12),              # implementação rápida (statsforecast)
}
preds += [to_standard(f.fit(y_train).predict(fh), name, f"{MONTHS}m") for name, f in models.items()]
```

Como todas as séries têm pelo menos 24 meses (`MIN_HISTORY`, seção 4.4), todos esses modelos
conseguem prever todos os pacientes.

### 5.2 Árvores como previsor global (XGBoost, LightGBM, CatBoost)

O sktime transforma qualquer regressor em previsor de séries com o `make_reduction`: cada mês vira
uma linha, com os `window_length` meses anteriores como variáveis, e **um único modelo** aprende com
todos os pacientes (`pooling="global"`). A previsão é **recursiva**: o mês previsto vira variável do
seguinte. A interface é a mesma das baselines (`fit`, `predict`, `to_standard`):

```python
from catboost import CatBoostRegressor
from lightgbm import LGBMRegressor
from sktime.forecasting.compose import make_reduction
from xgboost import XGBRegressor

trees = {   # perda Tweedie: custo em R$, com muitos zeros
    "lightgbm": LGBMRegressor(objective="tweedie", random_state=SEED, verbose=-1),
    "xgboost": XGBRegressor(objective="reg:tweedie", random_state=SEED),
    "catboost": CatBoostRegressor(loss_function="Tweedie:variance_power=1.5", random_seed=SEED, verbose=0),
}
for name, regressor in trees.items():
    forecaster = make_reduction(regressor, window_length=12, strategy="recursive", pooling="global")
    preds.append(to_standard(forecaster.fit(y_train).predict(fh), name, f"{MONTHS}m"))
```

- `window_length` (3, 6, 12) é hiperparâmetro, junto com os do regressor.
- Em 36 e 60 passos o erro da recursão se acumula: olhem o erro por ano do horizonte.

#### Alternativa mais rápida (se o `make_reduction` demorar demais)

O `make_reduction` prevê um paciente por vez. Com muitos pacientes e muitas combinações de
hiperparâmetros, pode demorar. A versão abaixo faz a mesma coisa para todos os pacientes de uma vez,
e é a usada pelo TabPFN
(seção 5.4).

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

- Serve para qualquer regressor com `fit`/`predict`: `LGBMRegressor(objective="tweedie")`,
  `CatBoostRegressor(loss_function="Tweedie:variance_power=1.5")` e o TabPFN (seção 5.4). Os três
  aceitam `NaN`.
- Os **meses desde o início da série** mudam de sentido entre os cenários: tempo no plano ×
  tempo desde o diagnóstico. Vejam no SHAP (`shap.TreeExplainer(model)`) como cada modelo a usa.

### 5.3 Prophet (um modelo por paciente, em paralelo)

```python
import logging
from joblib import Parallel, delayed
from prophet import Prophet



def prophet_patient(id_pessoa, series, end, **params):
    """1 Prophet para 1 paciente. series: custo mensal até o corte, na escala original."""
    future = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), end, freq="MS")
    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)          # o Prophet escreve muito no log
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

- Com `growth="linear"`, uma série curta extrapola a tendência dos poucos meses que tem, e em 3 a 5
  anos isso explode. Comparem com `"flat"`.
- A sazonalidade anual só é estimável com 2 anos ou mais de série (`yearly_seasonality="auto"`
  decide sozinho).

### 5.4 Modelos fundacionais (Chronos, TimesFM, TabPFN)

Modelos pré-treinados em milhões de séries, que preveem sem treino na nossa base (*zero-shot*).
São abertos: os pesos são baixados uma vez do Hugging Face e rodam numa máquina nossa, **sem
mandar dados para APIs externas**. Com GPU ficam bem mais rápidos: **se precisarem de GPU, avisem,
que criamos uma máquina no RunPod**. Sem GPU, prototipem com poucos pacientes.

**Chronos-Bolt** (`pip install chronos-forecasting`): recebe a série de cada paciente (de qualquer
tamanho) e devolve os meses seguintes, até 64 meses.

```python
import torch
from chronos import BaseChronosPipeline

pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map="cpu",
                                           torch_dtype=torch.float32)       # "cuda" se houver GPU


def chronos_all(train, end, batch=256):
    """Previsão de cada paciente, em lotes. Usa a MÉDIA prevista: a mediana de meses com muitos
    zeros é 0, e a soma (o custo total) sairia errada."""
    last = train.index.get_level_values("mes").max()                    # último mês visto (o corte)
    months = pd.date_range(last + pd.offsets.MonthBegin(1), end, freq="MS")
    ids, contexts = zip(*[(pid, torch.tensor(s.to_numpy(), dtype=torch.float32))
                          for pid, s in train["custo"].groupby(level="id_pessoa")])
    means = []
    for i in range(0, len(contexts), batch):
        _, mean = pipe.predict_quantiles(list(contexts[i:i + batch]), prediction_length=len(months),
                                         quantile_levels=[0.5])
        means.append(mean.numpy())
    pred = pd.DataFrame(np.vstack(means).clip(min=0), index=pd.Index(ids, name="id_pessoa"), columns=months)
    return pred.rename_axis(columns="mes").stack().rename("previsto").reset_index()


pred = chronos_all(y_train, END).assign(modelo="chronos_bolt_small", cenario=SCENARIO, corte=CUTOFF,
                                       horizonte=f"{MONTHS}m")
```

**TimesFM** (`pip install timesfm`, modelo `google/timesfm-2.0-500m-pytorch`): a mesma ideia, uma
lista de séries entra e o horizonte sai. A interface muda entre versões; sigam a documentação da
versão instalada e devolvam o resultado no formato padrão, como em `chronos_all`.

**TabPFN** (`pip install tabpfn`): um modelo fundacional para **tabelas**. Ele entra como o
regressor do previsor global da seção 5.2, no lugar da árvore. Ele aprende "em contexto" com um
número limitado de linhas, então treina com uma amostra fixa:

```python
from tabpfn import TabPFNRegressor


class SampledTabPFN:
    """TabPFN com uma amostra fixa das linhas de treino (ele tem limite de linhas)."""

    def __init__(self, max_rows=10_000, **params):
        self.max_rows, self.model = max_rows, TabPFNRegressor(random_state=SEED, **params)

    def fit(self, X, y):
        keep = np.random.default_rng(SEED).choice(len(y), size=min(len(y), self.max_rows), replace=False)
        self.model.fit(X[keep], y[keep])
        return self

    def predict(self, X):
        return self.model.predict(X)


model = fit_global(SampledTabPFN(), y_train)
pred = (predict_global(model, y_train, END)
        .assign(modelo="tabpfn_global", cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m"))
```

- `max_rows` é hiperparâmetro (o limite depende da versão do TabPFN). Como quase todas as linhas
  são meses com custo zero, testem também uma amostra que mantenha todos os meses com custo.
- A previsão é recursiva e vai a todos os pacientes em cada mês: com muitos pacientes e 60 meses,
  é lenta sem GPU.

### 5.5 Validação com Grid Search (horizonte de 1 ano: 3 cortes)

Montem `STARTS` e o painel (seções 4.3 e 4.4) com `END = pd.Timestamp("2023-12-31")`. Em cada
corte, o modelo treina com todos os meses até o corte e o erro é medido só na coorte daquele corte.
O Grid Search testa **todas** as combinações da grade da tarefa (a mesma para todos) e guarda o erro
médio de cada uma:

```python
from sklearn.base import clone
from sklearn.model_selection import ParameterGrid

VALIDATION_CUTS = pd.to_datetime(["2020-12-31", "2021-12-31", "2022-12-31"])
panel = panels[SCENARIO]
mes = panel.index.get_level_values("mes")


def validate(make_forecaster, months=12):
    """Erro médio de uma combinação nos cortes de validação. make_forecaster() devolve um
    forecaster novo (sem treino)."""
    results = []
    for cut in VALIDATION_CUTS:
        end = cut + pd.offsets.MonthEnd(months)
        fh_cut = ForecastingHorizon(pd.date_range(cut + pd.Timedelta(days=1), end, freq="MS"), is_relative=False)
        hist = history(panel, cut)                                       # séries com 24 meses ou mais
        pred = make_forecaster().fit(hist).predict(fh_cut)["custo"].clip(lower=0)
        ids = set(cohort_at(cut)["id_pessoa"]) & set(hist.index.get_level_values("id_pessoa"))
        in_cohort = panel.index.get_level_values("id_pessoa").isin(ids)
        real = panel.loc[(mes > cut) & (mes <= end) & in_cohort, "custo"].groupby("id_pessoa").sum()
        previsto = pred.groupby("id_pessoa").sum().reindex(real.index, fill_value=0)
        results.append(metrics(real, previsto))
    return pd.DataFrame(results).mean()


# a grade da tarefa para as árvores (exemplo com o LightGBM)
GRID = {"window_length": [3, 6, 12], "n_estimators": [200, 500], "learning_rate": [0.05, 0.1],
        "max_depth": [3, 6]}

rows = []
for params in ParameterGrid(GRID):
    window = params["window_length"]
    regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1,
                              **{k: v for k, v in params.items() if k != "window_length"})
    err = validate(lambda: make_reduction(clone(regressor), window_length=window, strategy="recursive",
                                          pooling="global"))
    rows.append({**params, "cenario": SCENARIO, "horizonte": "12m", **err})

grid = pd.DataFrame(rows)
grid = (grid.assign(montante_abs=grid["erro_montante_%"].abs())      # menor MAE; empate: menor |montante|
        .sort_values(["MAE", "montante_abs"]).drop(columns="montante_abs"))
grid.to_csv("hiperparametros_lightgbm.csv", index=False)               # a 1ª linha é a escolhida
```

- Para outro modelo, troquem só o que vai dentro do `lambda` (o forecaster) e a grade. Os modelos
  que não são do sktime (Prophet, Chronos) seguem o mesmo laço, trocando as linhas que treinam e
  preveem (`prophet_all(panel[mes <= cut], end)`, `chronos_all(panel[mes <= cut], end)`).
- No horizonte de 3 anos: `VALIDATION_CUTS = pd.to_datetime(["2018-12-31"])` e `months=36`.
- Paciente sem as datas cheias para a validação do seu horizonte: usa os mesmos hiperparâmetros da
  validação de 1 ano.

---

## 6. Continuação: séries paciente × grupo de procedimento

Código da continuação ([TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md](TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md)):
cada série é **um paciente com um grupo de procedimento** (o `rotulo`), com o custo daquele grupo
em cada mês. Usa tudo da seção 4 (`STARTS`, `panels`, `train`, `test`, `cohort_at`, `history`,
`cohorts`, `common`, `cancer_of`, `metrics`, `month`) e os modelos da seção 5. **Os dois cenários
continuam:** todas as séries de um paciente começam no início do cenário (`STARTS[cenário]`).

### 6.1 Ler os procedimentos e juntar nos grupos

Os 16 grupos da tarefa saem do `rotulo`, com a ajuda do `procedimento` e do `tipo` para o que
o `rotulo` deixa em `outros` (tabela na seção "Dados" da tarefa). Só os itens com valor
(`custo > 0`) entram; a base é grande, então lemos um bucket por vez.

```python
LAB = ["hemograma", "glicemia", "perfil lipidico", "funcao renal", "funcao hepatica", "tireoide", "eletrolitos",
       "inflamacao", "coagulacao", "urina", "cultura", "vitaminas e ferro", "hemoterapia"]
ENDOSCOPY = ["colonoscopia", "endoscopia", "broncoscopia"]
OTHERS = ["exame cardiaco", "raio-x", "fisioterapia", "mamografia", "funcao pulmonar", "psicologia", "urgencia"]
FROM_OTHERS = [   # itens que o `rotulo` deixa em "outros", reconhecidos pela descrição
    (r"^US\b", "ultrassom"),
    (r"IMUNO.?H?ISTOQUIM|PECA (?:ANATOMICA|CIRURGICA)|GRUPOS DE LINFONODOS|COLORACAO ESPECIAL", "anatomopatologico"),
    (r"CINTILOGRAFIA|\bPET\b|PET.?CT|MEDICINA NUCLEAR", "medicina nuclear"),
    (r"POLIPECTOMIA", "endoscopia"),
]


def task_group(items):
    """rotulo (+ procedimento e tipo) -> um dos 16 grupos da tarefa."""
    g = items["rotulo"].str.replace(r"^consulta:.*$", "consulta", regex=True)
    rest = g.str.startswith("outros")                                  # ainda sem grupo
    proc = items["procedimento"].fillna("")
    for pattern, name in FROM_OTHERS:
        hit = rest & proc.str.contains(pattern, regex=True)
        g, rest = g.mask(hit, name), rest & ~hit
    honorario = items["tipo"].eq("HONORARIO")
    g = g.mask(rest & honorario, "cirurgia e procedimentos").mask(rest & ~honorario, "outros exames")
    g = g.mask(g.isin(LAB), "laboratorio").mask(g.isin(ENDOSCOPY), "endoscopia").mask(g.isin(OTHERS), "demais")
    return g.mask(g.isin(["psa", "marcador tumoral"]), "marcador tumoral e psa")


def group_items(ids, end):
    """Custo de cada paciente x grupo x mês, só dos itens com valor, até `end`. Um bucket por vez."""
    parts = []
    for f in sorted((COST / "procedimentos").glob("bucket=*.parquet")):
        items = pd.read_parquet(f, columns=["id_pessoa", "data", "rotulo", "procedimento", "tipo", "custo"],
                                filters=[("id_pessoa", "in", ids), ("data", "<=", end), ("custo", ">", 0)])
        items = items.assign(grupo=task_group(items), mes=month(items["data"]))
        parts.append(items.groupby(["id_pessoa", "grupo", "mes"])["custo"].sum())
    return pd.concat(parts)


one = group_items([196573], END)            # os grupos de 1 paciente, mês a mês
print(one.groupby("grupo").sum().sort_values(ascending=False))
```

### 6.2 Painel paciente × grupo (os meses sem o grupo valem 0)

```python
def group_panel(starts, end):
    """(id_pessoa, grupo, mes): do início do cenário até `end`, todos os meses de cada grupo que o
    paciente teve com valor; mês sem o grupo = 0. Itens antes do início do cenário ficam de fora."""
    s = group_items(list(starts.index), end)
    pairs = s.index.droplevel("mes").unique().to_frame(index=False)
    first = pairs["id_pessoa"].map(starts)                             # início do cenário
    m0 = first.dt.year * 12 + first.dt.month - 1                       # mês como número inteiro
    n = (end.year * 12 + end.month - m0).clip(lower=0)                 # meses do início até `end`
    rep = pairs.loc[pairs.index.repeat(n)]
    m = m0.loc[rep.index].to_numpy() + rep.groupby(level=0).cumcount().to_numpy()
    rep = rep.assign(mes=pd.to_datetime(pd.DataFrame({"year": m // 12, "month": m % 12 + 1, "day": 1})).to_numpy())
    return s.reindex(pd.MultiIndex.from_frame(rep), fill_value=0).to_frame()


def group_history(panel, cut):
    """Os meses até o corte, só dos pacientes com pelo menos MIN_HISTORY meses de série e só dos
    grupos que o paciente teve com valor até o corte (os outros não têm série: o previsto é 0)."""
    h = panel[panel.index.get_level_values("mes") <= cut]
    keys = ["id_pessoa", "grupo"]
    n_months = h.groupby(level=keys)["custo"].transform("size")
    seen = h.groupby(level=keys)["custo"].transform("sum") > 0
    return h[(n_months >= MIN_HISTORY) & seen]


group_panels = {name: group_panel(starts, END) for name, starts in STARTS.items()}
group_train = {name: group_history(p, CUTOFF) for name, p in group_panels.items()}

for name, t in group_train.items():
    pairs = t.index.droplevel("mes").unique()
    per_patient = pairs.to_frame(index=False).groupby("id_pessoa").size()
    print(f"{name}: {len(pairs):,} séries; {per_patient.mean():.1f} grupos por paciente; séries por grupo:")
    print(pairs.to_frame(index=False)["grupo"].value_counts().head(15))
```

Duas conferências (passo 3 da tarefa):

```python
# 1) a soma dos grupos de cada paciente x mês é o `custo` de series/mensal (o painel da tarefa 1)
total = group_panels["plano"]["custo"].groupby(level=["id_pessoa", "mes"]).sum()
monthly = panels["plano"]["custo"]
print(f"maior diferença: R$ {(monthly - total.reindex(monthly.index, fill_value=0)).abs().max():.2f}")  # ~0

# 2) os pacientes do treino são os da tarefa 1 (menos os sem nenhum custo até o corte)
for name in group_train:
    g = set(group_train[name].index.get_level_values("id_pessoa"))
    t = set(train[name].index.get_level_values("id_pessoa"))
    print(f"{name}: {len(g - t)} fora da tarefa 1 (deve ser 0); {len(t - g)} sem nenhuma série")
```

O real do paciente no teste continua sendo o `test` da seção 4.4 (todos os grupos, inclusive os que
ele não tinha até o corte).

### 6.3 Rodar os modelos: um por série ou um por grupo

O painel de **um grupo** tem o mesmo formato da tarefa 1, `(id_pessoa, mes)`. Por isso todo o
código da seção 5 serve sem mudança, um grupo por vez:

- **séries temporais e fundacionais** (baselines, AutoETS, AutoARIMA, Prophet, Chronos, TimesFM):
  um modelo por série, como antes;
- **árvores e TabPFN**: um modelo global **por grupo**, com todos os pacientes daquele grupo.

```python
from sklearn.base import clone

SCENARIO = "sentinela"          # rode tudo para "plano" e para "sentinela"
y_train = group_train[SCENARIO]


def by_group(run, y_train):
    """Roda `run(painel de 1 grupo)` em cada grupo e junta, com a coluna `grupo`. `run` recebe o
    painel (id_pessoa, mes) do grupo e devolve um DataFrame com id_pessoa e mes."""
    parts = [run(y.droplevel("grupo")).assign(grupo=grupo) for grupo, y in y_train.groupby(level="grupo")]
    return pd.concat(parts, ignore_index=True)


def to_patient(pred):
    """Soma os grupos: a previsão por paciente x mês, no formato padrão da tarefa 1 (seção 4.6)."""
    keys = ["id_pessoa", "mes", "modelo", "cenario", "corte", "horizonte"]
    return pred.groupby(keys, as_index=False)["previsto"].sum()


# baselines (seção 5.1), por série
preds = [by_group(lambda y: to_standard(clone(f).fit(y).predict(fh), name, f"{MONTHS}m"), y_train)
         for name, f in baselines.items()]

# árvore via sktime (seção 5.2): um modelo global por grupo
regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1)
preds.append(by_group(lambda y: to_standard(
    make_reduction(clone(regressor), window_length=12, strategy="recursive", pooling="global").fit(y).predict(fh),
    "lightgbm", f"{MONTHS}m"), y_train))

# Prophet, Chronos e o previsor global vetorizado (seções 5.2 a 5.4), do mesmo jeito:
#   by_group(lambda y: prophet_all(y, END).assign(modelo="prophet", ...), y_train)
#   by_group(lambda y: chronos_all(y, END).assign(modelo="chronos_bolt_small", ...), y_train)
#   by_group(lambda y: predict_global(fit_global(SampledTabPFN(), y), y, END).assign(...), y_train)
```

Salvem a previsão **por grupo** (com a coluna `grupo`), e usem a soma por paciente nas métricas:

```python
pred = preds[-1]                                  # a de um modelo
pred.to_parquet(f"previsoes_lightgbm_{SCENARIO}_{MONTHS}m_grupo.parquet", index=False)
pred_patient = to_patient(pred)                   # é o `pred` das seções 4.7 e 4.8
```

**Conferência das baselines:** `to_patient` das baselines dá **a mesma previsão** das baselines da
tarefa 1 (a média dos últimos 12 meses de cada grupo, somada, é a média do total; o mesmo para o
último ano repetido). Se não der, há erro na montagem das séries.

### 6.4 Validação com Grid Search

Igual à seção 5.5 (mesmos `VALIDATION_CUTS`, `panel`, `mes` e grade), com um modelo por grupo. O
erro continua sendo o do **custo total do paciente** no horizonte (a soma dos grupos):

```python
gpanel = group_panels[SCENARIO]


def validate_groups(make_forecaster, months=12):
    """Como `validate` (seção 5.5): treina por grupo, soma os grupos por paciente e mede o erro do
    custo total do paciente, só na coorte de cada corte."""
    results = []
    for cut in VALIDATION_CUTS:
        end = cut + pd.offsets.MonthEnd(months)
        fh_cut = ForecastingHorizon(pd.date_range(cut + pd.Timedelta(days=1), end, freq="MS"), is_relative=False)
        hist = group_history(gpanel, cut)
        pred = by_group(lambda y: make_forecaster().fit(y).predict(fh_cut).clip(lower=0).reset_index(), hist)
        ids = set(cohort_at(cut)["id_pessoa"]) & set(history(panel, cut).index.get_level_values("id_pessoa"))
        in_cohort = panel.index.get_level_values("id_pessoa").isin(ids)
        real = panel.loc[(mes > cut) & (mes <= end) & in_cohort, "custo"].groupby("id_pessoa").sum()
        previsto = pred.groupby("id_pessoa")["custo"].sum().reindex(real.index, fill_value=0)
        results.append(metrics(real, previsto))
    return pd.DataFrame(results).mean()


rows = []
for params in ParameterGrid(GRID):
    window = params["window_length"]
    regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1,
                              **{k: v for k, v in params.items() if k != "window_length"})
    err = validate_groups(lambda: make_reduction(clone(regressor), window_length=window, strategy="recursive",
                                                 pooling="global"))
    rows.append({**params, "cenario": SCENARIO, "horizonte": "12m", **err})

grid = pd.DataFrame(rows)
grid = (grid.assign(montante_abs=grid["erro_montante_%"].abs())
        .sort_values(["MAE", "montante_abs"]).drop(columns="montante_abs"))
grid.to_csv("hiperparametros_lightgbm_grupo.csv", index=False)           # a 1ª linha é a escolhida
```

- Os modelos que não são do sktime trocam a linha do `pred` (ex.:
  `by_group(lambda y: prophet_all(y, end), hist)`, que já devolve a coluna `previsto` no lugar de
  `custo`).
- As regras de 3 anos, 5 anos, teste extra e datas cheias são as da seção 5.5.

### 6.5 Métricas: bottom-up do grupo ao paciente

**As métricas são as da tarefa 1, no custo do paciente.** `pred_patient` (seção 6.3, a soma da
previsão dos grupos de cada paciente) entra como `pred` nas seções 4.7 e 4.8, e o resto é igual à
tarefa 1 (inclusive as duas comparações entre os cenários).

**Grupos novos** (figura 5 do passo 2 e passo 9 da tarefa): quanto do custo real do horizonte vem de
grupos que o paciente não tinha até o corte, e que por isso têm previsto 0:

```python
g = group_panels["plano"]                         # o real por grupo, com todos os grupos do horizonte
after = g.index.get_level_values("mes") > CUTOFF
in_cohort = g.index.get_level_values("id_pessoa").isin(cohorts[SCENARIO])          # ou `common`
real_group = g.loc[after & in_cohort, "custo"]                                   # paciente x grupo x mês
seen = real_group.index.droplevel("mes").isin(group_train[SCENARIO].index.droplevel("mes").unique())
print(f"{real_group[~seen].sum() / real_group.sum():.1%} do custo real do horizonte vem de grupos novos")
```

**Tarefa 1 × esta tarefa**, no mesmo modelo, cenário, horizonte e recorte (usem o mesmo nome de
`modelo` nas duas):

```python
t1 = pd.read_csv("metricas_lightgbm.csv")
t2 = pd.read_csv("metricas_lightgbm_grupo.csv")
comp = t1.merge(t2, on=["modelo", "cenario", "horizonte", "recorte"], suffixes=("_tarefa1", "_grupo"))
comp[["modelo", "cenario", "horizonte", "recorte", "MAE_tarefa1", "MAE_grupo", "WAPE_tarefa1", "WAPE_grupo"]]
```

---

## 7. Atalho: o pacote `trajectories`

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

## 8. Mais

- **O que significa cada coluna:** dica no cabeçalho das tabelas dos apps, ou
  `trajectories/domains/clinical/interface/dictionary.py` e `trajectories/domains/cost/interface/dictionary.py`.
- **Como os grupos e o tipo de câncer são definidos:** aba **Introdução** dos apps.
- **Ver um paciente:** `python src/processing/main.py cost app` (aba Paciente: custo por dia, mês e ano).
