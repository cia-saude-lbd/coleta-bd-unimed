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
desta etapa não usa os procedimentos, só o custo mensal; eles servem para entender o custo de um
paciente (o que ele fez em cada mês).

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

Há **dois cenários de histórico**, com os mesmos pacientes e o mesmo período a prever:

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
```

### 4.1 Até quando vão os dados, e a data de corte

O **corte** é o último dia que o modelo pode ver; tudo depois dele é o futuro a prever.

```python
by_month = pd.read_parquet(COST / "series" / "por_cancer_mensal.parquet")
total = by_month[by_month["cancer"] == "3 cânceres"].set_index("mes")[["custo", "n_pacientes"]]
print(total.tail(8))      # último mês com dado; os últimos caem de repente? (atraso de faturamento)

MONTHS = 12                                     # horizonte: 12 (próximo ano), 36 (3 anos) ou 60 (5 anos)
CUTOFF = pd.Timestamp("2024-12-31")             # último dia visto pelo modelo (sempre 31/dez)
END = CUTOFF + pd.offsets.MonthEnd(MONTHS)      # último mês previsto
```

Cada horizonte tem o seu corte, para que os meses a prever existam na base (2015 a 2025):

| horizonte | corte de teste | prevê |
|---|---|---|
| 12 meses (próximo ano) | 31/12/2024 | 2025 |
| 36 meses (3 anos) | 31/12/2022 | 2023 a 2025 |
| 60 meses (5 anos) | 31/12/2020 | 2021 a 2025 |

Como o corte é sempre 31/dez, o "ano 1" do horizonte é o ano civil seguinte ao corte.

> **Atraso de faturamento:** as contas dos últimos meses da base podem ainda não ter chegado todas.
> Se `total.tail()` mostrar uma queda brusca no fim, não use esses meses como teste: recue **todos**
> os cortes.

### 4.2 Coorte: quem entra na previsão

Pacientes com um dos 3 cânceres **já diagnosticados no corte** (sentinela até o corte) e que ainda
estavam no plano no corte. O diagnóstico depois do corte é futuro: usar seria vazamento. A coorte é
a **mesma nos dois cenários**.

```python
patients = pd.read_parquet(COST / "pacientes.parquet", columns=[
    "id_pessoa", *[f"cancer_{c}" for c in CANCERS], "tipo_cancer", "sentinela_data",
    "data_inclusao", "data_exclusao", "primeiro_procedimento"])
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
vai sair, e o custo zero depois da saída é um resultado real. Reporte esses pacientes à parte. **Em 3
e 5 anos isso pesa muito** (saída do plano, óbito): muitos pacientes não chegam ao fim do horizonte.

```python
# quem sai do plano dentro do horizonte (para reportar à parte)
left = cohort.set_index("id_pessoa")["data_exclusao"].between(CUTOFF, END, inclusive="right")
print(f"{left.mean():.0%} saem do plano no horizonte de {MONTHS} meses")
```

### 4.3 O início da série em cada cenário

```python
month = lambda d: d.dt.to_period("M").dt.start_time              # data -> 1º dia do mês

c = cohort.set_index("id_pessoa")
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
- No cenário `sentinela`, quem foi diagnosticado perto do corte tem **poucos meses** de série (às
  vezes 1). Esse é um dos pontos a observar: como cada modelo lida com séries curtas.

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


panels = {name: monthly_panel(starts, END) for name, starts in STARTS.items()}
train = {name: p[p.index.get_level_values("mes") <= CUTOFF] for name, p in panels.items()}

# o "real" do horizonte é o mesmo nos dois cenários (os meses depois do corte)
test = panels["plano"][panels["plano"].index.get_level_values("mes") > CUTOFF]

for name, t in train.items():
    n = t.groupby("id_pessoa").size()
    print(f"{name}: {len(n):,} pacientes; meses de histórico: mediana {n.median():.0f}, mínimo {n.min()}, "
          f"máximo {n.max()}; {(n < 12).mean():.0%} com menos de 12 meses")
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
| `mes` | 2025-01-01 (1º dia do mês) |
| `previsto` | custo previsto no mês (R$, **na escala original**, ≥ 0) |
| `modelo` | `"lightgbm_global"` |
| `cenario` | `"plano"` ou `"sentinela"` |
| `corte` | 2024-12-31 |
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
band = pd.cut(length, [0, 3, 6, 12, 24, np.inf], labels=["1-3", "4-6", "7-12", "13-24", "25+"])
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
