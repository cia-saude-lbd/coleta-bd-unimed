# Tutorial 2 (tarefa 2): o custo por grupo de procedimento e por paciente × grupo

Continuação do [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md) (o
tutorial 1).

Código da [TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md](TAREFA_PREVISAO_PACIENTE_PROCEDIMENTO.md) (a
"tarefa 2"). Tudo é **só no cenário `sentinela`** (a série começa no diagnóstico), com **os mesmos
modelos e o mesmo código de séries temporais da tarefa 1**. O que muda é **o que é uma série**:

| | uma série é | quantas séries | o que se mede |
|---|---|---|---|
| **tarefa 1** | 1 paciente | 1 por paciente | o custo do paciente |
| **parte 1** | 1 câncer × 1 grupo de procedimento (o custo somado dos pacientes da coorte) | 3 cânceres × 8 grupos = 24 | o custo de cada grupo em cada câncer |
| **parte 2** | 1 paciente × 1 grupo de procedimento | 8 por paciente | o custo do paciente = a soma dos 8 grupos previstos |

> **O código da tarefa 1 roda sem mudança.** Ele usa o painel do sktime com o índice
> `(id_pessoa, mes)`. Aqui o primeiro nível guarda **o id da série**: `"pulmao|internacao"` na
> parte 1 e `"123456|internacao"` (paciente 123456, grupo internação) na parte 2. O nome do nível
> continua `id_pessoa` só para que as funções da tarefa 1 (`history`, `to_standard`, `prophet_all`,
> `timesfm_all`, `timestral_all`, `fit_global`, `predict_global`) funcionem sem mudança. Depois da
> previsão, `split_ids` (seção 2) separa o id de novo.

Na parte 2, as **variáveis do paciente** (seção 3) entram assim (seção 5):

- **árvores e TabPFN:** todas (sexo, idade, tipo de câncer, meses desde o diagnóstico e comorbidades
  até o corte) e o grupo da série;
- **TimesFM e Timestral:** o grupo da série, o sexo, o tipo de câncer, a idade e os meses desde o
  diagnóstico, **sem as comorbidades**;
- **AutoETS, AutoARIMA e Prophet:** só a série, como na tarefa 1.

A seção 8 mostra quais delas mais explicam o custo.

**As duas partes são independentes** (como na tarefa): terminem uma antes de começar a outra. Cada
passo da tarefa e a seção deste tutorial com o código:

| passo da tarefa | parte 1 (tarefa, 5.1) | parte 2 (tarefa, 5.2) |
|---|---|---|
| montar as séries | passo 1: seções 0, 1 e 2 | passo 1: seções 0, 1 e 2 |
| análise descritiva | passo 2: o código da tarefa 1, nas séries `pa` | passo 2: o código da tarefa 1, nas séries `pg` |
| variáveis do paciente | — | passo 3: seção 3 |
| baselines | passo 3: seção 4 | passo 4: não rodam (seção 7.2) |
| hiperparâmetros | passo 4: seção 6, com `PART = 1` | passo 5: seção 6, com `PART = 2` |
| treino final e teste | passo 5: seção 4 | passo 6: seção 5 |
| métricas | passo 6: seção 7.1 | passo 7: seção 7.2 |
| gráficos | passo 7: seção 7.1 | passo 8: seção 7.2 |
| quais variáveis explicam o custo | — | passo 9: seção 8 |

Com as duas partes prontas (tarefa, 5.3), o passo 1 (parte 1 × parte 2) está na seção 9.

## 0. Antes de começar: o preparo da tarefa 1

Este tutorial **não repete** o que é igual à tarefa 1. Rodem antes, no mesmo notebook, o código do
[TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md) (o "tutorial 1", da tarefa 1):

| seção do tutorial 1 | o que vem de lá |
|---|---|
| 4 (início) e 4.1 | `COST`, `CANCERS`, `SEED`, `DATA_START`, `MIN_HISTORY`, `MONTHS`, `CUTOFF`, `END` |
| 4.2 a 4.4 | `patients`, `cohort_at`, `active`, `cancer_of`, `STARTS`, `month`, `panels`, `history`, `train`, `test`, `cohorts` |
| 4.6 a 4.8 | o formato padrão das previsões, o bottom-up e `metrics` |
| 5.1 | `fh`, `to_standard`, as baselines, o AutoETS e o AutoARIMA |
| 5.2 | os regressores das árvores e a versão rápida (`LAGS`, `_matrix`, `_features`, `fit_global`, `predict_global`) |
| 5.3 | `prophet_all` (Prophet) |
| 5.4 | `timesfm_all` (TimesFM), `timestral_all` (Timestral) e `SampledTabPFN` (TabPFN) |
| 5.5 | `VALIDATION_CUTS` e `GRID` |

O tutorial 1 monta os dois cenários. **Nesta tarefa, usem só o `sentinela`**:

```python
SCENARIO = "sentinela"                    # a tarefa 2 só usa o sentinela
panel = panels[SCENARIO]                  # o custo de cada paciente desde o diagnóstico (a série da tarefa 1)
```

- A coorte é `cohorts["sentinela"]`, a mesma da tarefa 1 nesse cenário.
- Quando este tutorial cita "seção 4.4 do tutorial 1", é do TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md. As seções
  1 a 9 abaixo são deste arquivo.

## 1. O custo de cada grupo, por paciente e mês

O custo de cada item está em `procedimentos/` (coluna `custo`), com o grupo dele (coluna
`categoria`, os 8 grupos da tarefa). Somando os itens de cada paciente, mês e grupo, sai o custo do
grupo no mês. **Os 8 grupos somados dão exatamente o custo do paciente da tarefa 1**: o
`series/mensal/` é a soma dos mesmos itens.

```python
GROUPS = ["consultas ambulatoriais", "exames laboratoriais", "exames de imagem", "procedimentos oncologicos",
          "internacao", "cirurgias", "outros exames", "servicos complementares"]
ids = list(STARTS[SCENARIO].index)                     # os pacientes com série (seção 4.3 do tutorial 1)

parts = []
for f in sorted((COST / "procedimentos").glob("bucket=*.parquet")):     # um bucket por vez
    items = pd.read_parquet(f, columns=["id_pessoa", "data", "categoria", "custo"],
                            filters=[("id_pessoa", "in", ids)])
    items["mes"] = month(items["data"])
    items["categoria"] = items["categoria"].astype(str)
    parts.append(items.groupby(["id_pessoa", "mes", "categoria"])["custo"].sum())   # item sem valor soma 0
group_cost = (pd.concat(parts).groupby(level=[0, 1, 2]).sum()
              .unstack("categoria", fill_value=0).reindex(columns=GROUPS, fill_value=0))

# conferência: os 8 grupos somam o custo da tarefa 1 em cada paciente e mês
diff = group_cost.sum(axis=1).reindex(panel.index, fill_value=0) - panel["custo"]
print(f"maior diferença: R$ {diff.abs().max():.2f}")    # deve ser ~0
```

- A leitura passa pela base de procedimentos inteira, um bucket por vez: demora. Rodem uma vez e
  salvem `group_cost` (`group_cost.to_parquet("custo_grupo_mensal.parquet")`); ele serve para todos os
  cortes.
- **Os itens sem valor contam 0**, como na tarefa 1 (o medicamento da quimioterapia e a diária da
  internação quase sempre vêm sem valor). Não imputem valor.
- Se a diferença não for ~0, ou se a coluna `categoria` não existir, **avisem o coordenador** antes
  de seguir.

## 2. As séries das duas partes

Cada paciente tem, para cada grupo, uma série desde o diagnóstico até `END`. **Mês sem item do grupo
vale 0**, como na tarefa 1.

```python
def full_months(starts, end):
    """(id_pessoa, mes): de cada início até `end`, todos os meses (o mesmo da seção 4.4 do tutorial 1)."""
    return pd.MultiIndex.from_tuples(
        [(pid, m) for pid, start in starts.items() for m in pd.date_range(start, end, freq="MS")],
        names=["id_pessoa", "mes"])


# paciente x mês, desde o diagnóstico; 1 coluna por grupo (R$)
wide = group_cost.reindex(full_months(STARTS[SCENARIO], END), fill_value=0)


def as_series(w):
    """Tabela (x, mes) x grupos -> painel do sktime com 1 série por x × grupo. O id da série é "x|grupo";
    o nível continua com o nome `id_pessoa` para o código da tarefa 1 funcionar sem mudança."""
    long = w.rename_axis(columns="grupo").stack().rename("custo").reset_index()
    long["id_pessoa"] = long["id_pessoa"].astype(str) + "|" + long["grupo"]
    return long.set_index(["id_pessoa", "mes"])[["custo"]].sort_index()


pg = as_series(wide)                     # PARTE 2: 1 série por paciente × grupo
```

**Parte 1: uma série por câncer × grupo**, somando os pacientes **da coorte do corte** (os mesmos
em que o erro da tarefa 1 é medido). Quem tem 2 cânceres entra nos 2, como na tarefa 1. Como a coorte
muda com o corte, as séries da parte 1 são montadas **para cada data de corte**:

```python
cancer_long = (patients.melt(id_vars="id_pessoa", value_vars=[f"cancer_{c}" for c in CANCERS], var_name="cancer")
               .query("value")
               .assign(cancer=lambda d: d["cancer"].str.removeprefix("cancer_"))[["id_pessoa", "cancer"]])


def cohort_ids(cut):
    """A coorte do `sentinela` no corte, a mesma da tarefa 1: diagnosticados até o corte, no plano até
    jun/2025 e com pelo menos MIN_HISTORY meses desde o diagnóstico."""
    return set(cohort_at(cut)["id_pessoa"]) & set(history(panel, cut).index.get_level_values("id_pessoa"))


def aggregate_panel(ids):
    """PARTE 1: 1 série por câncer × grupo, com a soma do custo dos pacientes `ids` em cada mês."""
    w = wide[wide.index.get_level_values("id_pessoa").isin(ids)].reset_index().merge(cancer_long, on="id_pessoa")
    agg = w.drop(columns="id_pessoa").groupby(["cancer", "mes"]).sum()
    return as_series(agg.rename_axis(index=["id_pessoa", "mes"]))


pa = aggregate_panel(cohort_ids(CUTOFF))                     # PARTE 1 no corte de teste
print(pa.groupby(level="id_pessoa")["custo"].sum().round(0))  # as 24 séries e o custo total de cada uma
```

Para separar o id da série depois da previsão e somar a parte 2 por paciente:

```python
def split_ids(pred, first="id_pessoa"):
    """'123456|internacao' -> as colunas `first` (o paciente; na parte 1, use first="cancer") e grupo."""
    parts = pred["id_pessoa"].astype(str).str.split("|", n=1, expand=True)
    return pred.drop(columns="id_pessoa").assign(**{first: parts[0].to_numpy(), "grupo": parts[1].to_numpy()})


def to_patient(pred):
    """PARTE 2: a previsão de cada paciente × grupo somada por paciente e mês. Sai no formato padrão
    da tarefa 1 e entra direto nas seções 4.7 e 4.8 dela."""
    p = split_ids(pred)
    p["id_pessoa"] = p["id_pessoa"].astype(panel.index.get_level_values("id_pessoa").dtype)
    keys = [c for c in p.columns if c not in ("previsto", "grupo")]
    return p.groupby(keys, as_index=False)["previsto"].sum()
```

- **Parte 1, por que só a coorte:** o erro é medido no custo dos mesmos pacientes da tarefa 1. Como
  todos da coorte têm pelo menos 24 meses desde o diagnóstico, **nos 24 meses antes do corte ninguém
  entra nem sai**: a parte recente da série é sempre dos mesmos pacientes. Antes disso a série
  cresce, porque os pacientes vão sendo diagnosticados.
- **Parte 2:** as 8 séries de um paciente têm o mesmo início e o mesmo tamanho da série dele na
  tarefa 1. O `history` (seção 4.4 do tutorial 1) filtra as curtas do mesmo jeito.
- **Confiram:** na parte 2, a soma das 8 séries de um paciente é a série dele na tarefa 1; na parte
  1, há 24 séries.

## 3. As variáveis do paciente (parte 2)

| variável | coluna | de onde vem |
|---|---|---|
| sexo | `sexo` (M = 1, F = 0; `I`, indeterminado, ~1%, fica vazio) | `pacientes.parquet` |
| tipo de câncer | `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal` (0/1) | `pacientes.parquet` |
| idade **no mês previsto** | `idade` | a data de nascimento e o mês |
| meses desde o diagnóstico **no mês previsto** | `meses_desde_diagnostico` | a posição do mês na série (já é variável na tarefa 1) |
| comorbidades **até o corte** | `n_comorbidades` e 0/1 das 10 mais frequentes no treino (`comorb_...`) | `detalhes/comorbidades/` |
| grupo da série | `grupo_<grupo>` (0/1) | o id da série |

```python
CANCER_COLS = ["cancer_pulmao", "cancer_prostata", "cancer_colorretal"]

aux = pd.read_parquet(COST / "pacientes.parquet", columns=["id_pessoa", "sexo", "data_nascimento", *CANCER_COLS],
                      filters=[("id_pessoa", "in", ids)]).set_index("id_pessoa")
aux["sexo"] = aux["sexo"].map({"M": 1.0, "F": 0.0})           # "I" (indeterminado, ~1%) e vazio -> NaN
aux[CANCER_COLS] = aux[CANCER_COLS].astype(float)             # 1 = tem o câncer (pode ter mais de um)
aux["data_nascimento"] = pd.to_datetime(aux["data_nascimento"])
print("sem sexo:", aux["sexo"].isna().sum(), "| sem data de nascimento:", aux["data_nascimento"].isna().sum())
```

**As comorbidades até a data de corte.** `detalhes/comorbidades/` tem **uma linha por comorbidade
registrada**: `id_pessoa`, `data` (quando foi registrada), `comorbidade` (o nome) e `classificacao`.
**A data só serve para filtrar:** em cada data de corte, o paciente recebe as comorbidades
registradas **até aquele dia**, e o modelo não vê a data.

> **Não usem `n_comorbidades` nem `comorbidades` do `pacientes.parquet`.** Elas juntam todas as datas,
> inclusive depois do corte: seria vazamento.

```python
import re
import unicodedata

comorb = pd.read_parquet(COST / "detalhes" / "comorbidades", columns=["id_pessoa", "data", "comorbidade"],
                         filters=[("id_pessoa", "in", ids)])
comorb["data"] = pd.to_datetime(comorb["data"])
comorb["comorbidade"] = comorb["comorbidade"].astype(str)


def slug(text):
    """'Hipertensão não complicada' -> 'hipertensao_nao_complicada' (para o nome da coluna)."""
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def comorbidities_until(cut):
    """As comorbidades registradas até o corte: (id_pessoa, comorbidade), sem repetição."""
    c = comorb[comorb["data"] <= cut]
    return c[["id_pessoa", "comorbidade"]].drop_duplicates()


def top_comorbidities(pids, cut, n=10):
    """As `n` comorbidades com mais pacientes entre `pids` (os pacientes do treino), registradas até o
    corte. No empate, a ordem alfabética."""
    c = comorbidities_until(cut)
    freq = c[c["id_pessoa"].isin(pids)]["comorbidade"].value_counts().sort_index()
    return freq.sort_values(ascending=False, kind="stable").head(n).index.tolist()


def comorbidity_features(pids, cut, top):
    """1 linha por paciente: nº de comorbidades diferentes até o corte e 0/1 de cada uma das `top`."""
    c = comorbidities_until(cut)
    c = c[c["id_pessoa"].isin(pids)]
    out = pd.DataFrame(index=pd.Index(pids, name="id_pessoa"))
    out["n_comorbidades"] = c.groupby("id_pessoa").size().reindex(out.index, fill_value=0)
    has = set(zip(c["id_pessoa"], c["comorbidade"]))
    for name in top:
        out[f"comorb_{slug(name)}"] = [int((pid, name) in has) for pid in out.index]
    return out.astype(float)
```

**As variáveis de cada série.** As variáveis do paciente são as mesmas nas 8 séries dele; muda só o
grupo:

```python
def patient_vars(pids, cut, top):
    """1 linha por paciente: o sexo, o câncer, a idade no diagnóstico e as comorbidades até o corte."""
    p = aux.reindex(pids)
    out = p[["sexo", *CANCER_COLS]].copy()
    out["idade_diagnostico"] = (STARTS[SCENARIO].reindex(pids) - p["data_nascimento"]).dt.days / 365.25
    return out.join(comorbidity_features(pids, cut, top))


def series_static(series_ids, pv):
    """1 linha por série paciente × grupo: o grupo (0/1) e as variáveis do paciente `pv`."""
    idx = pd.Index(series_ids, name="id_pessoa")
    parts = pd.Series(series_ids).str.split("|", n=1, expand=True)
    groups = pd.DataFrame({f"grupo_{slug(g)}": (parts[1] == g).to_numpy(dtype=float) for g in GROUPS}, index=idx)
    patient = pv.reindex(parts[0].astype(pv.index.dtype).to_numpy()).set_axis(idx)
    return pd.concat([groups, patient], axis=1)


def static_at(train, cut):
    """As variáveis das séries de `train` no corte: as 10 comorbidades vêm do treino deste corte."""
    series_ids = train.index.get_level_values("id_pessoa").unique()
    pids = pd.Index(series_ids.str.split("|").str[0].astype(aux.index.dtype)).unique()
    top = top_comorbidities(pids, cut)
    return series_static(series_ids, patient_vars(pids, cut, top)), top


y2 = history(pg, CUTOFF)                 # PARTE 2: as séries paciente × grupo até o corte
static, TOP = static_at(y2, CUTOFF)
print("as 10 comorbidades do treino:", TOP)
print(static.drop(columns="idade_diagnostico").mean().round(3))     # % de séries com cada 0/1
```

- **A idade entra no mês previsto:** a idade no diagnóstico mais os meses desde o diagnóstico (seção 5).
  Ela é conhecida em qualquer mês futuro, então não é vazamento.
- **As comorbidades entram como estavam no corte**, iguais em todos os meses da série. Nada depois do
  corte entra. Exemplo (ilustrativo): hipertensão registrada em mar/2016, diabetes em ago/2019 e
  insuficiência renal em mai/2022 dão `n_comorbidades` = 1 no corte de 2018, 2 no de 2020 e 3 no de
  2023.
- **As 10 comorbidades são escolhidas em cada data de corte**, com os pacientes do treino daquele
  corte (`static_at`).

**O que anotar em cada data de corte** (passo 3 da parte 2), para as de teste e as de validação:

```python
CUTS = pd.to_datetime(["2018-12-31", "2019-12-31", "2020-12-31", "2021-12-31",
                       "2022-12-31", "2023-12-31", "2024-12-31"])     # os cortes de teste e de validação
notes, shares = [], {}
for cut in CUTS[CUTS <= END]:
    h = history(pg, cut)
    st, top = static_at(h, cut)
    owner = st.index.str.split("|").str[0].astype(aux.index.dtype)
    patient = st.groupby(owner).first()                                # 1 linha por paciente
    cohort = cohort_ids(cut)
    notes.append({
        "corte": cut, "pacientes_treino": len(patient), "series_treino": len(st),
        "pacientes_coorte": int(patient.index.isin(cohort).sum()), "series_coorte": int(owner.isin(cohort).sum()),
        "sem_sexo": int(patient["sexo"].isna().sum()),
        "sem_data_nascimento": int(aux["data_nascimento"].reindex(patient.index).isna().sum()),
        "maior_data_comorbidade": comorb.loc[comorb["id_pessoa"].isin(patient.index) & (comorb["data"] <= cut), "data"].max(),
    })
    shares[cut.date()] = (100 * patient[[f"comorb_{slug(c)}" for c in top]].mean()).set_axis(top).round(1)

pd.DataFrame(notes).to_csv("variaveis_por_corte.csv", index=False)
pd.DataFrame(shares).to_csv("comorbidades_por_corte.csv")              # % de pacientes com cada uma das 10
pd.DataFrame(notes)
```

- `history` e `cohort_ids` só enxergam até o `END` do painel: os cortes depois dele ficam de fora.
  Com `END = 2025-06-30` (o do teste extra), saem todos de uma vez.
- `comorbidades_por_corte.csv`: uma coluna por corte e uma linha por comorbidade; vazio = ela não
  está entre as 10 daquele corte.
- **Confiram:** `maior_data_comorbidade` nunca passa do corte; os pacientes da coorte são os mesmos
  do `sentinela` da tarefa 1; e, em `static`, só as colunas `grupo_...` mudam entre as 8 séries de um
  paciente.
- Há registros com data **depois do fim da base** (jun/2025) e antes de 2015. O filtro pela data de
  corte resolve: os de depois do corte não entram, e os de antes de 2015 entram.

## 4. Parte 1: prever as séries câncer × grupo

São 24 séries: **todos os modelos da tarefa 1 rodam como lá**, trocando o `y_train` pela parte 1. As
séries da parte 1 não têm variáveis do paciente (são a soma de muitos pacientes).

```python
y1 = history(pa, CUTOFF)                 # as 24 séries até o corte
tag = lambda p, model: p.assign(modelo=model, cenario=SCENARIO, corte=CUTOFF, horizonte=f"{MONTHS}m")

# baselines, AutoETS e AutoARIMA (seção 5.1 do tutorial 1)
preds1 = [to_standard(f.fit(y1).predict(fh), name, f"{MONTHS}m") for name, f in baselines.items()]
# preds1 += [to_standard(f.fit(y1).predict(fh), name, f"{MONTHS}m") for name, f in models.items()]

# árvores (seção 5.2) e TabPFN (seção 5.4): a versão rápida, sem variáveis
LAGS = 12
model = fit_global(clone(base), y1)                                    # `base`: o regressor (ex.: XGBoost)
preds1.append(tag(predict_global(model, y1, END), "xgboost"))
# preds1.append(tag(predict_global(fit_global(SampledTabPFN(), y1), y1, END), "tabpfn"))

# Prophet (5.3), TimesFM e Timestral (5.4)
# preds1.append(tag(prophet_all(y1, END, growth="flat", yearly_seasonality="auto"), "prophet"))
# preds1.append(tag(timesfm_all(y1, END), "timesfm_2.5"))
# preds1.append(tag(timestral_all(y1, END), "timestral_28m"))

for p in preds1:
    name = p["modelo"].iloc[0]
    split_ids(p, first="cancer").to_parquet(f"previsoes_{name}_{SCENARIO}_{MONTHS}m_grupo.parquet", index=False)
```

- **Cada aluno roda os seus três modelos** (as linhas comentadas mostram onde entra cada um); as
  baselines rodam uma vez.
- As árvores usam a **versão rápida** da seção 5.2 do tutorial 1 (`fit_global`,
  `predict_global`), também na validação (seção 6). Com 24 séries, o treino é rápido.
- Os valores das séries da parte 1 são grandes (R$ de centenas de pessoas por mês). A perda Tweedie
  e as variáveis em `log1p` lidam com isso; não mudem a escala.

## 5. Parte 2: prever as séries paciente × grupo

**Filtro: série com menos de 3 meses com custo até o corte não é prevista por modelo.** Com 1 ou 2
meses com custo no histórico inteiro (ou nenhum, como quem nunca teve cirurgia), não há o que um
modelo de série temporal aprender. A previsão dessas séries é **0**, em **todos os modelos**, e o
modelo roda só nos outros grupos daquele paciente. O paciente continua com os 8 grupos somados (os
filtrados entram com 0), e o custo total dele continua comparável entre os modelos.

```python
MIN_MONTHS_WITH_COST = 3                 # a regra da tarefa: 3 meses com custo (não 12 nem 24)


def with_cost(train, min_months=MIN_MONTHS_WITH_COST):
    """Só as séries com pelo menos `min_months` meses com custo até o corte. As outras têm previsão 0."""
    n = (train["custo"] > 0).groupby(level="id_pessoa").transform("sum")
    return train[n >= min_months]


y2m = with_cost(y2)                      # as séries que os modelos preveem (todos os modelos da parte 2)

# para o documento: quantas séries foram filtradas, por grupo, e quanto do custo real do horizonte estava nelas
pid_type = panel.index.get_level_values("id_pessoa").dtype
all_ids = y2.index.get_level_values("id_pessoa").unique()
mes_g = pg.index.get_level_values("mes")
real_h = pg.loc[(mes_g > CUTOFF) & (mes_g <= END), "custo"].groupby(level="id_pessoa").sum()
filt = split_ids(pd.DataFrame({"id_pessoa": all_ids,
                               "filtrada": ~all_ids.isin(y2m.index.get_level_values("id_pessoa")),
                               "real": real_h.reindex(all_ids, fill_value=0).to_numpy()}))
filt = filt[filt["id_pessoa"].astype(pid_type).isin(cohorts[SCENARIO])]    # na coorte, onde o erro é medido


def filtered_share(g):
    return pd.Series({"series": len(g), "filtradas": g["filtrada"].sum(), "filtradas_%": 100 * g["filtrada"].mean(),
                      "custo_real_nelas_%": 100 * g.loc[g["filtrada"], "real"].sum() / g["real"].sum()})


filtered = filt.groupby("grupo").apply(filtered_share, include_groups=False).reindex(GROUPS)
filtered.loc["total"] = filtered_share(filt)
filtered.to_csv(f"series_filtradas_{MONTHS}m.csv")
filtered.round(1)

# AutoETS, AutoARIMA e Prophet: só a série (com y2m)
# preds2 = [to_standard(f.fit(y2m).predict(fh), name, f"{MONTHS}m") for name, f in models.items()]
# preds2.append(tag(prophet_all(y2m, END, growth="flat", yearly_seasonality="auto"), "prophet"))
# árvores, TabPFN, TimesFM e Timestral: com as variáveis, mais abaixo (também com y2m)
```

- `custo_real_nelas_%` é o quanto do custo real do horizonte está em séries com previsão 0: **é o teto
  do que esta abordagem pode acertar**. A tabela `series_filtradas_<horizonte>.csv` vai para o
  documento de resultados, para cada horizonte.
- Na previsão, as séries filtradas não aparecem: na soma por paciente (`to_patient`) e nas métricas
  elas valem 0 (a seção 4.7 do tutorial 1 completa com 0).
- As variáveis do paciente (`static`, seção 3) continuam vindo de `y2`, com todas as séries: as 10
  comorbidades são as dos pacientes do treino, tenham eles séries filtradas ou não.
- As baselines **não precisam rodar de novo**: a média dos últimos 12 meses e o último ano repetido
  de cada grupo, somados, dão exatamente as baselines da tarefa 1 (`sentinela`).
- **São até 8 vezes mais séries que na tarefa 1.** Os modelos de uma série por vez demoram bem mais:
  testem antes com uma amostra de pacientes para estimar o tempo e, se precisar, avisem (máquina no
  RunPod).

**Árvores e TabPFN com as variáveis.** É a versão rápida da seção 5.2 do tutorial 1, com as
variáveis de cada série (o grupo e as do paciente) e a idade no mês previsto no fim de cada linha:

```python
def _static(ids, static):
    """As variáveis fixas de cada série (na ordem de `ids`) e a idade no diagnóstico."""
    S = static.reindex(ids)
    return S.drop(columns="idade_diagnostico").to_numpy(float), S["idade_diagnostico"].to_numpy(float)


def _rows(x, age, month, s, a0):
    """As variáveis da tarefa 1 (custo e data) + as da série + a idade no mês previsto."""
    return np.column_stack([_features(x, age, month), s, a0 + age / 12]).astype(np.float32)


def feature_names(static):
    return ([f"custo_lag{k}" for k in range(LAGS, 0, -1)] + ["custo_media_12m", "meses_desde_diagnostico", "mes_do_ano"]
            + [c for c in static.columns if c != "idade_diagnostico"] + ["idade"])


def fit_global_x(model, train, static):
    """Como o fit_global da tarefa 1 (1 modelo para todas as séries, cada mês vira uma linha), com as
    variáveis da série."""
    ids, months, x = _matrix(train)
    s, a0 = _static(ids, static)
    age = np.cumsum(~np.isnan(x), axis=1) - 1                       # meses desde o diagnóstico
    X, y = [], []
    for j, mes in enumerate(months):
        col = LAGS + j
        ok = age[:, col] >= 1
        if ok.any():
            X.append(_rows(x[ok, :col], age[ok, col], mes.month, s[ok], a0[ok]))
            y.append(x[ok, col])
    model.fit(np.vstack(X), np.concatenate(y))
    model.columns_ = feature_names(static)                          # para o SHAP (seção 8)
    return model


def predict_global_x(model, train, static, end):
    """Como o predict_global da tarefa 1 (recursivo, todas as séries de uma vez), com as variáveis."""
    ids, months, x = _matrix(train)
    s, a0 = _static(ids, static)
    age = (~np.isnan(x)).sum(axis=1)
    future = pd.date_range(months[-1] + pd.offsets.MonthBegin(1), end, freq="MS")
    out = np.empty((len(ids), len(future)))
    for j, mes in enumerate(future):
        out[:, j] = model.predict(_rows(x, age + j, mes.month, s, a0)).clip(min=0)
        x = np.column_stack([x, out[:, j]])
    pred = pd.DataFrame(out, index=ids, columns=future)
    return pred.rename_axis(columns="mes").stack().rename("previsto").reset_index()


from lightgbm import LGBMRegressor
from sklearn.base import clone

LAGS = 12
regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1)
model = fit_global_x(clone(regressor), y2m, static)
pred2 = tag(predict_global_x(model, y2m, static, END), "lightgbm")
split_ids(pred2).to_parquet(f"previsoes_lightgbm_{SCENARIO}_{MONTHS}m_paciente_grupo.parquet", index=False)
pred = to_patient(pred2)                 # o custo do paciente: entra nas seções 4.7 e 4.8 do tutorial 1

# XGBoost e CatBoost: troquem o regressor (seção 5.2 do tutorial 1). TabPFN (seção 5.4):
#   model = fit_global_x(SampledTabPFN(), y2m, static)
```

- As colunas de cada linha (com `LAGS = 12`, 39 colunas): o custo dos 12 meses anteriores e a média
  de 12 meses (`log1p`), os meses desde o diagnóstico e o mês do ano (como na tarefa 1), os 8
  `grupo_...`, o sexo, os 3 cânceres, `n_comorbidades`, as 10 `comorb_...` e a idade no mês.
- **Um modelo só para todos os grupos**, como na tarefa 1 (um modelo para todos os pacientes): ele
  sabe o grupo de cada série pelas colunas `grupo_...`.
- O treino tem até 8 vezes mais linhas que na tarefa 1 (as linhas já saem em `float32`). Se faltar
  memória, avisem.
- No treino, as comorbidades do corte valem para todos os meses da série. Nada depois do corte entra.

**TimesFM e Timestral com as variáveis.** Os dois recebem, além da série, as variáveis que **se
conhecem também nos meses previstos**: o grupo da série, o sexo, o câncer, a idade e os meses desde o
diagnóstico. **As comorbidades não entram neles** (só nas árvores e no TabPFN). As duas funções abaixo
montam essas variáveis para cada série, do 1º mês dela até o último mês previsto:

```python
KNOWN_CHANNELS = ["sexo", *CANCER_COLS, "idade", "meses_desde_diagnostico"]


def known_patient(m, n_future):
    """As variáveis de cada paciente nos meses da matriz `m` (pacientes x meses, NaN antes do
    diagnóstico) e nos `n_future` meses seguintes: (pacientes, canais, meses + n_future), na ordem de
    KNOWN_CHANNELS. NaN antes do diagnóstico e onde falta o dado (sexo `I`, sem data de nascimento)."""
    future = pd.date_range(m.columns[-1] + pd.offsets.MonthBegin(1), periods=n_future, freq="MS")
    months = np.concatenate([m.columns.to_numpy(), future.to_numpy()])
    outside = np.hstack([m.isna().to_numpy(), np.zeros((len(m), n_future), bool)])   # antes do diagnóstico
    p = aux.reindex(m.index)
    series = [np.repeat(p[c].to_numpy(np.float32)[:, None], len(months), axis=1) for c in ["sexo", *CANCER_COLS]]
    idade = (months[None, :] - p["data_nascimento"].to_numpy()[:, None]) / np.timedelta64(1, "D") / 365.25
    series.append(idade.astype(np.float32))
    series.append(np.cumsum(~outside, axis=1).astype(np.float32) - 1)  # meses desde o diagnóstico
    arr = np.stack(series, axis=1)
    arr[np.repeat(outside[:, None, :], arr.shape[1], axis=1)] = np.nan
    return arr


KNOWN_NAMES = [f"grupo_{slug(g)}" for g in GROUPS] + KNOWN_CHANNELS


def known_series(train, end):
    """As variáveis de cada série paciente × grupo de `train`, na ordem do timestral_all, nos meses de
    `train` e nos meses previstos até `end`: (séries, canais, meses + horizonte), na ordem de
    KNOWN_NAMES (o grupo, 0/1 em 8 canais, e as variáveis do paciente)."""
    m = train["custo"].unstack("mes").sort_index(axis=1)               # séries x meses
    n_future = len(pd.date_range(m.columns[-1] + pd.offsets.MonthBegin(1), end, freq="MS"))
    parts = pd.Series(m.index).str.split("|", n=1, expand=True)
    pid = parts[0].astype(aux.index.dtype).to_numpy()
    pm = m.groupby(pid).first()                                        # pacientes x meses (o NaN é o mesmo nos grupos)
    patient = known_patient(pm, n_future)[pm.index.get_indexer(pid)]
    outside = np.hstack([m.isna().to_numpy(), np.zeros((len(m), n_future), bool)])
    groups = np.stack([np.repeat((parts[1] == g).to_numpy(np.float32)[:, None], outside.shape[1], axis=1)
                       for g in GROUPS], axis=1)
    groups[np.repeat(outside[:, None, :], len(GROUPS), axis=1)] = np.nan
    return np.concatenate([groups, patient], axis=1)
```

**Timestral** (`known_covariates`: covariáveis conhecidas no passado e no futuro):

```python
known = known_series(y2m, END)
pred2 = tag(timestral_all(y2m, END, known=known), "timestral_28m")
split_ids(pred2).to_parquet(f"previsoes_timestral_{SCENARIO}_{MONTHS}m_paciente_grupo.parquet", index=False)
```

- É o mesmo `timestral_all` da tarefa 1 (seção 5.4 do tutorial 1); só muda o `known=`.
- A matriz `known` tem séries × 14 canais (8 grupos + 6 variáveis) × meses (até o corte + o
  horizonte). Se faltar memória, montem por lote de pacientes.
- O Timestral aceita `NaN` (sexo `I`, sem data de nascimento): não preencham.

**TimesFM** (XReg, as covariáveis do TimesFM 2.5). Precisa de uma cópia do modelo compilada com
`return_backcast=True`. Se o `forecast_with_covariates` pedir outra biblioteca, instalem o extra de
covariáveis na pasta do TimesFM (`pip install -e ".[torch,xreg]"`):

```python
import timesfm

tfm_x = timesfm.TimesFM_2p5_200M_torch.from_pretrained("google/timesfm-2.5-200m-pytorch")
tfm_x.compile(timesfm.ForecastConfig(
    max_context=1024, max_horizon=256, normalize_inputs=True, use_continuous_quantile_head=True,
    force_flip_invariance=True, infer_is_positive=True, fix_quantile_crossing=True,
    return_backcast=True))                                             # o XReg exige return_backcast=True


def timesfm_x_all(train, end, model=tfm_x, batch=1024, drop=()):
    """O timesfm_all da tarefa 1 com covariáveis. Fixas em cada série: o grupo, o sexo e os cânceres.
    Mês a mês, do 1º mês da série ao último previsto: a idade e os meses desde o diagnóstico.
    `drop`: covariáveis que ficam de fora (seção 8)."""
    last = train.index.get_level_values("mes").max()
    months = pd.date_range(last + pd.offsets.MonthBegin(1), end, freq="MS")
    ids, series = zip(*[(sid, s.to_numpy(dtype=np.float32))
                        for sid, s in train["custo"].groupby(level="id_pessoa")])
    parts = pd.Series(ids).str.split("|", n=1, expand=True)
    p = aux.reindex(parts[0].astype(aux.index.dtype).to_numpy())
    born = p["data_nascimento"].to_numpy()
    a0 = (STARTS[SCENARIO].reindex(p.index).to_numpy() - born) / np.timedelta64(1, "D") / 365.25
    a0 = np.where(np.isnan(a0), np.nanmedian(a0), a0)                  # sem data de nascimento: a mediana
    t = [np.arange(len(s) + len(months), dtype=float) for s in series] # meses desde o diagnóstico
    covs = {
        "dynamic_numerical_covariates": {"meses_desde_diagnostico": t,
                                         "idade": [a + ti / 12 for a, ti in zip(a0, t)]},
        "static_categorical_covariates": {
            "grupo": parts[1].tolist(),
            "sexo": p["sexo"].map({1.0: "M", 0.0: "F"}).fillna("I").tolist(),
            **{c: p[c].fillna(0).astype(int).tolist() for c in CANCER_COLS}},
    }
    covs = {kind: {k: v for k, v in d.items() if k not in drop} for kind, d in covs.items()}
    means = []
    for i in range(0, len(series), batch):
        b = slice(i, i + batch)
        _, quantiles = model.forecast_with_covariates(
            inputs=list(series[b]), xreg_mode="xreg + timesfm",
            **{kind: {k: v[b] for k, v in d.items()} for kind, d in covs.items() if d})
        means.append(np.asarray(quantiles)[:, :len(months), 0])        # (séries, meses): a média
    pred = pd.DataFrame(np.vstack(means).clip(min=0), index=pd.Index(ids, name="id_pessoa"), columns=months)
    return pred.rename_axis(columns="mes").stack().rename("previsto").reset_index()


pred2 = tag(timesfm_x_all(y2m, END), "timesfm_2.5")
split_ids(pred2).to_parquet(f"previsoes_timesfm_{SCENARIO}_{MONTHS}m_paciente_grupo.parquet", index=False)
```

- Como na tarefa 1, usa a **média** prevista (posição 0 dos quantis), e não a mediana.
- **Como o TimesFM usa as covariáveis:** em cada lote, ele ajusta uma regressão linear das
  covariáveis com todas as séries do lote juntas e prevê com o modelo o que a regressão não explica
  (`"xreg + timesfm"`). É por comparar as séries entre si que o sexo, o câncer e o grupo, fixos
  dentro de cada série, ajudam. Por isso o lote é maior que na tarefa 1 (`batch=1024`): não usem
  lotes pequenos.
- A idade de quem não tem data de nascimento é a mediana dos outros, porque a regressão não aceita
  vazio. O sexo `I` vira uma categoria.
- Se a versão instalada mudar a interface, ajustem só a chamada de `forecast_with_covariates`.

**AutoETS, AutoARIMA e Prophet ficam só com a série**, como na tarefa 1. Eles ajustam **uma série de
cada vez**. Dentro de uma série, o sexo, o câncer e o grupo são constantes, e o modelo não os separa
do nível da série. A idade e os meses desde o diagnóstico crescem 1 mês a cada mês: são uma
tendência em linha reta, e iguais entre si.

## 6. Validação com Grid Search

Igual à seção 5.5 do tutorial 1: os mesmos `VALIDATION_CUTS`, a mesma grade e a mesma regra
de escolha. **Cada parte escolhe os seus hiperparâmetros**, com o seu erro, e roda esta seção
**separada**: `PART = 1` na parte 1 e `PART = 2` na parte 2.

- **parte 1:** o MAE do custo total de cada série câncer × grupo no horizonte, com as séries montadas
  na coorte de cada corte de validação;
- **parte 2:** o MAE do custo total de cada **paciente** no horizonte (a soma dos 8 grupos), só na
  coorte de cada corte, como na tarefa 1.

```python
from sklearn.model_selection import ParameterGrid


def validate_part(fit_predict, part, months=12):
    """Erro médio de uma combinação nos cortes de validação. fit_predict(hist, cut, end) treina com
    `hist` e devolve (id_pessoa, mes, previsto)."""
    results = []
    for cut in VALIDATION_CUTS:
        end = cut + pd.offsets.MonthEnd(months)
        ids = cohort_ids(cut)
        p = aggregate_panel(ids) if part == 1 else pg
        hist = history(p, cut)
        pred = fit_predict(hist, cut, end)
        mes_p = p.index.get_level_values("mes")
        real = p.loc[(mes_p > cut) & (mes_p <= end), "custo"].groupby(level="id_pessoa").sum()
        prev = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
        if part == 2:                    # o custo total do PACIENTE (a soma dos grupos), só na coorte
            patient = real.index.str.split("|").str[0].astype(panel.index.get_level_values("id_pessoa").dtype)
            real, prev = real.groupby(patient).sum(), prev.groupby(patient).sum()
            real, prev = real[real.index.isin(ids)], prev[prev.index.isin(ids)]
        results.append(metrics(real, prev))
    return pd.DataFrame(results).mean()


def trees(make_model, lags, part):
    """fit_predict das árvores e do TabPFN (versão rápida): na parte 2, com as variáveis da série."""
    def fit_predict(hist, cut, end):
        global LAGS
        LAGS = lags
        if part == 1:
            return predict_global(fit_global(make_model(), hist), hist, end)
        static, _ = static_at(hist, cut)                               # as variáveis: de todas as séries
        hist = with_cost(hist)                                         # o filtro dos 3 meses com custo
        return predict_global_x(fit_global_x(make_model(), hist, static), hist, static, end)
    return fit_predict


PART = 1                                                               # 1 na parte 1; 2 na parte 2
part_name = {1: "grupo", 2: "paciente_grupo"}[PART]

rows = []
for params in ParameterGrid(GRID):                                     # a grade da seção 5.5 do tutorial 1
    lags = params["window_length"]
    regressor = LGBMRegressor(objective="tweedie", tweedie_variance_power=1.5, random_state=SEED, verbose=-1,
                              **{k: v for k, v in params.items() if k != "window_length"})
    err = validate_part(trees(lambda: clone(regressor), lags, PART), PART)
    rows.append({**params, "cenario": SCENARIO, "horizonte": "12m", "parte": PART, **err})
grid = pd.DataFrame(rows)
grid = (grid.assign(montante_abs=grid["erro_montante_%"].abs())
        .sort_values(["MAE", "montante_abs"]).drop(columns="montante_abs"))
grid.to_csv(f"hiperparametros_lightgbm_{part_name}.csv", index=False)  # a 1ª linha é a escolhida
```

Para os outros modelos, troquem só o `fit_predict` (e a grade do modelo, a da tarefa 1):

| modelo | `fit_predict = lambda hist, cut, end: ...` |
|---|---|
| TabPFN | `trees(lambda: SampledTabPFN(), lags, PART)` (a grade é só `lags`: 3, 6, 12) |
| AutoETS, AutoARIMA | `to_standard(make_forecaster().fit(hist if PART == 1 else with_cost(hist)).predict(ForecastingHorizon(pd.date_range(cut + pd.Timedelta(days=1), end, freq="MS"), is_relative=False)), "x", "")` |
| Prophet | `prophet_all(hist if PART == 1 else with_cost(hist), end, **params)` |
| TimesFM | parte 1: `timesfm_all(hist, end)`; parte 2: `timesfm_x_all(with_cost(hist), end)` |
| Timestral | parte 1: `timestral_all(hist, end, model=...)`; parte 2: `timestral_all(with_cost(hist), end, model=..., known=known_series(with_cost(hist), end))` |

- **Na parte 2, todos os modelos usam `with_cost(hist)`**: o filtro dos 3 meses com custo vale em
  cada corte de validação, como no teste. As séries filtradas entram com 0 na soma do paciente.
- As regras de 3 anos, 5 anos, teste extra e datas cheias são as da seção 5.5 do tutorial 1.
- Na parte 2, a validação das árvores treina com todas as séries a cada combinação: é a etapa mais
  demorada. Rodem a grade inteira (não cortem combinações).

## 7. Métricas

### 7.1 Parte 1: o custo de cada câncer × grupo

O real é a mesma série depois do corte. As métricas saem para cada previsão da seção 4 (os seus
modelos **e as baselines**), na mesma tabela:

```python
from pathlib import Path

mes_a = pa.index.get_level_values("mes")
real1 = pa.loc[(mes_a > CUTOFF) & (mes_a <= END), "custo"]                        # série x mês
year_n = real1.index.get_level_values("mes").year - CUTOFF.year                    # ano do horizonte: 1, 2...


def part1_metrics(pred1):
    """Parte 1: as métricas de uma previsão no total das 24 séries e por ano do horizonte, e o erro do
    montante de cada série câncer × grupo."""
    prev1 = pred1.set_index(["id_pessoa", "mes"])["previsto"].reindex(real1.index, fill_value=0)
    total1 = pd.DataFrame({"real": real1.groupby(level="id_pessoa").sum(),
                           "previsto": prev1.groupby(level="id_pessoa").sum()})
    total1["erro_montante_%"] = 100 * (total1["previsto"] - total1["real"]) / total1["real"]
    by_year = (pd.DataFrame({"real": real1, "previsto": prev1})
               .groupby([real1.index.get_level_values("id_pessoa"), year_n]).sum())
    rows = [{"recorte": "total", **metrics(total1["real"], total1["previsto"])}]
    rows += [{"recorte": f"ano_{y}", **metrics(g["real"], g["previsto"])} for y, g in by_year.groupby(level=1)]
    met = pd.DataFrame(rows).assign(modelo=pred1["modelo"].iloc[0], cenario=SCENARIO, horizonte=f"{MONTHS}m")
    met = met[["modelo", "cenario", "horizonte", "recorte", "MAE", "RMSE", "R2", "WAPE", "erro_montante_%"]]
    return met, split_ids(total1.reset_index(), first="cancer")


tables = []
for pred1 in preds1:                                                   # os seus modelos e as baselines
    name = pred1["modelo"].iloc[0]
    met1, series_err = part1_metrics(pred1)
    path = Path(f"metricas_{name}_grupo.csv")
    met1.to_csv(path, mode="a", header=not path.exists(), index=False)  # acrescenta o horizonte
    series_err.to_csv(f"erro_series_{name}_{MONTHS}m_grupo.csv", index=False)
    tables.append(met1)
pd.concat(tables).sort_values(["recorte", "MAE"])                      # os modelos e as baselines juntos
```

- `metricas_<modelo>_grupo.csv` tem uma linha por horizonte × recorte (o total das 24 séries e
  cada ano do horizonte). Se rodarem um horizonte de novo, apaguem as linhas antigas dele antes.
- `erro_series_<modelo>_<horizonte>_grupo.csv` tem o real, o previsto e o erro do montante de cada
  série câncer × grupo.

**Gráficos (passo 7 da parte 1).** As 24 séries, cada uma com o histórico e o real (linha contínua)
e o previsto (tracejado), uma figura por modelo:

```python
import matplotlib.pyplot as plt


def plot_part1(pred1):
    """As 24 séries câncer × grupo de uma previsão: o histórico, o real e o previsto."""
    name = pred1["modelo"].iloc[0]
    prev = pred1.set_index(["id_pessoa", "mes"])["previsto"]
    fig, axes = plt.subplots(len(GROUPS), len(CANCERS), figsize=(15, 26), sharex=True)
    for i, g in enumerate(GROUPS):
        for j, c in enumerate(CANCERS):
            sid, ax = f"{c}|{g}", axes[i, j]
            real = pa.loc[sid, "custo"]
            real = real[real.index <= END]
            ax.plot(real.index, real.to_numpy(), label="real")
            ax.plot(prev.loc[sid].index, prev.loc[sid].to_numpy(), "--", label="previsto")
            ax.axvline(CUTOFF, color="gray", ls=":")
            ax.set_title(sid, fontsize=9)
    axes[0, 0].legend()
    fig.supylabel("custo por mês (R$)")
    fig.suptitle(f"{name}, {MONTHS}m: as 24 séries câncer × grupo")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(f"series_{name}_{MONTHS}m_grupo.png", dpi=120)


for pred1 in preds1:
    plot_part1(pred1)
```

### 7.2 Parte 2: o custo do paciente

`to_patient(pred2)` entra como `pred` nas seções 4.7 e 4.8 do tutorial 1, **sem mudança**:
as métricas são exatamente as da tarefa 1, e o arquivo é `metricas_<modelo>_paciente_grupo.csv`, com
as mesmas colunas. Além delas, o erro **de cada grupo** no custo total do paciente:

```python
mes_g = pg.index.get_level_values("mes")
real2 = pg.loc[(mes_g > CUTOFF) & (mes_g <= END), "custo"].groupby(level="id_pessoa").sum()   # paciente × grupo
prev2 = pred2.groupby("id_pessoa")["previsto"].sum().reindex(real2.index, fill_value=0)
g2 = split_ids(pd.DataFrame({"id_pessoa": real2.index, "real": real2.to_numpy(), "previsto": prev2.to_numpy()}))
g2 = g2[g2["id_pessoa"].astype(panel.index.get_level_values("id_pessoa").dtype).isin(cohorts[SCENARIO])]
by_group = g2.groupby("grupo").apply(lambda g: metrics(g["real"], g["previsto"]), include_groups=False)
name = pred2["modelo"].iloc[0]
by_group.to_csv(f"erro_grupos_{name}_{MONTHS}m_paciente_grupo.csv")
by_group
```

**As baselines da parte 2 não rodam:** são as linhas `sentinela` do `metricas_baselines.csv` da
tarefa 1 (a média dos últimos 12 meses e o último ano repetido de cada grupo, somados, dão exatamente
as baselines da tarefa 1). Como o csv da parte 2 tem as mesmas colunas, as duas tabelas se juntam:

```python
baselines_t1 = pd.read_csv("metricas_baselines.csv").query("cenario == 'sentinela'")   # da tarefa 1
mine = pd.read_csv(f"metricas_{name}_paciente_grupo.csv")
pd.concat([baselines_t1, mine])                                       # os seus modelos e as baselines juntos
```

**Gráficos (passo 8 da parte 2).** Os gráficos 1 (resposta da PP1: projetado × real por paciente em
1, 3 e 5 anos, por câncer) e 2 (erro por ano do horizonte) são os da tarefa 1, com
`pred = to_patient(pred2)`. O gráfico 3 mostra, para alguns pacientes da coorte, o custo mensal real e
previsto de cada grupo e da soma:

```python
import matplotlib.pyplot as plt


def plot_patient(pred2, pid):
    """1 paciente: o custo mensal real (desde o diagnóstico) e o previsto de cada grupo e da soma."""
    name = pred2["modelo"].iloc[0]
    future = pd.date_range(CUTOFF + pd.Timedelta(days=1), END, freq="MS")
    prev = pred2.set_index(["id_pessoa", "mes"])["previsto"]
    p = pd.DataFrame({g: prev.reindex(pd.MultiIndex.from_product([[f"{pid}|{g}"], future])).fillna(0).to_numpy()
                      for g in GROUPS}, index=future)                  # os grupos filtrados: 0
    real = wide.loc[pid]
    real = real[real.index <= END]
    p["soma"], real = p.sum(axis=1), real.assign(soma=real.sum(axis=1))
    fig, axes = plt.subplots(3, 3, figsize=(15, 9), sharex=True)
    for ax, col in zip(axes.flat, [*GROUPS, "soma"]):
        ax.plot(real.index, real[col].to_numpy(), label="real")
        ax.plot(p.index, p[col].to_numpy(), "--", label="previsto")
        ax.axvline(CUTOFF, color="gray", ls=":")
        ax.set_title(col, fontsize=9)
    axes[0, 0].legend()
    fig.supylabel("custo por mês (R$)")
    fig.suptitle(f"{name}, {MONTHS}m: paciente {pid}")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(f"paciente_{pid}_{name}_{MONTHS}m.png", dpi=120)


examples = pd.Series(sorted(cohorts[SCENARIO])).sample(4, random_state=SEED)   # 4 pacientes fixos da coorte
for pid in examples:
    plot_patient(pred2, pid)
```

- Usem os mesmos 4 pacientes em todos os modelos (o `random_state=SEED` garante isso).

## 8. Quais variáveis explicam o custo (parte 2)

Três formas, que se completam:

| forma | em quais modelos | o que diz |
|---|---|---|
| **importância por permutação**, por grupo de variáveis | árvores e TabPFN | quanto o erro do custo total do paciente **piora** sem a informação do grupo (o mesmo critério para todos os modelos) |
| **SHAP** | árvores | quais variáveis **aumentam** e quais **diminuem** o custo previsto, série a série |
| **retirar um grupo** das covariáveis | TimesFM e Timestral | quanto o erro piora sem o grupo |

**Importância por permutação.** Embaralhar uma variável **entre os pacientes** quebra a ligação entre
ela e o paciente, sem mexer no resto: as 8 séries de um paciente recebem os valores de outro paciente
(o mesmo para as 8). Quanto mais o MAE do custo total do paciente piora, mais o modelo depende da
variável. Usem o modelo já escolhido no **teste** (nada é treinado de novo) e o `real_year` da seção
4.7 do tutorial 1:

```python
LAGS = 12          # o `lags` do modelo escolhido: a validação (seção 6) deixa o LAGS com o último da grade

VAR_GROUPS = {
    "sexo": ["sexo"],
    "idade": ["idade_diagnostico"],
    "tipo de câncer": CANCER_COLS,
    "comorbidades": ["n_comorbidades", *[c for c in static.columns if c.startswith("comorb_")]],
}


def patient_total_mae(model, hist, static, end, real):
    """MAE do custo total do paciente no horizonte (a soma dos grupos previstos)."""
    pred = to_patient(predict_global_x(model, hist, static, end))
    prev = pred.groupby("id_pessoa")["previsto"].sum().reindex(real.index, fill_value=0)
    return (prev - real).abs().mean()


def permutation_by_group(model, hist, static, end, real, repeats=5, groups=VAR_GROUPS):
    """Quanto o MAE do custo total do paciente piora ao embaralhar, entre os pacientes, as variáveis de
    cada grupo (as outras ficam iguais). Média e desvio de `repeats` embaralhamentos."""
    pid = hist.index.get_level_values("id_pessoa").str.split("|").str[0].astype(real.index.dtype)
    hist = hist[pid.isin(real.index)]                                  # só as séries da coorte (mais rápido)
    static = static.reindex(hist.index.get_level_values("id_pessoa").unique())
    base = patient_total_mae(model, hist, static, end, real)
    owner = static.index.str.split("|").str[0]
    rng = np.random.default_rng(SEED)
    rows = []
    for group, cols in groups.items():
        patient = static[cols].groupby(owner).first()                  # 1 linha por paciente
        for r in range(repeats):
            shuffled = pd.DataFrame(patient.to_numpy()[rng.permutation(len(patient))],
                                    index=patient.index, columns=cols)
            sp = static.copy()
            sp[cols] = shuffled.reindex(owner).to_numpy()              # o mesmo paciente nas 8 séries
            rows.append({"grupo": group, "aumento_MAE": patient_total_mae(model, hist, sp, end, real) - base})
    out = pd.DataFrame(rows).groupby("grupo")["aumento_MAE"].agg(["mean", "std"])
    return out.assign(aumento_pct=100 * out["mean"] / base).sort_values("mean", ascending=False)


perm = permutation_by_group(model, y2m, static, END, real_year)
perm.to_csv(f"permutacao_lightgbm_{MONTHS}m.csv")
perm
```

- `aumento_pct`: quanto o MAE piora, em % do MAE do modelo. Perto de 0 = o modelo quase não usa a
  variável.
- A idade é embaralhada no diagnóstico; nos meses previstos ela cresce a partir do valor embaralhado.
- O custo até o corte e os meses desde o diagnóstico não entram na permutação: eles são a própria
  série. O SHAP mostra o peso deles.

**SHAP (árvores).** Mostra, em cada série, quanto cada variável empurra o custo previsto do 1º mês
depois do corte para cima ou para baixo:

```python
import shap


def rows_at_cut(hist, static):
    """As variáveis do 1º mês previsto de cada série (o que o modelo vê no corte), com os nomes."""
    ids, months, x = _matrix(hist)
    s, a0 = _static(ids, static)
    age = (~np.isnan(x)).sum(axis=1)
    first = months[-1] + pd.offsets.MonthBegin(1)
    return pd.DataFrame(_rows(x, age, first.month, s, a0), index=ids, columns=feature_names(static))


rows = rows_at_cut(y2m, static)
sample = rows.sample(min(len(rows), 5000), random_state=SEED)          # uma amostra fixa das séries
values = shap.TreeExplainer(model).shap_values(sample.to_numpy())
shap.summary_plot(values, sample.to_numpy(), feature_names=model.columns_)

SHAP_GROUPS = {
    "custo até o corte": lambda c: c.startswith("custo_"),
    "meses desde o diagnóstico": lambda c: c == "meses_desde_diagnostico",
    "mês do ano": lambda c: c == "mes_do_ano",
    "grupo da série": lambda c: c.startswith("grupo_"),
    "idade": lambda c: c == "idade",
    "sexo": lambda c: c == "sexo",
    "tipo de câncer": lambda c: c.startswith("cancer_"),
    "comorbidades": lambda c: c == "n_comorbidades" or c.startswith("comorb_"),
}
group_of = lambda c: next(g for g, belongs in SHAP_GROUPS.items() if belongs(c))
abs_shap = pd.DataFrame(np.abs(values), columns=model.columns_, index=sample.index)
print(abs_shap.mean().groupby(group_of).sum().sort_values(ascending=False))   # por grupo de variáveis

# o que mais pesa em cada grupo de procedimento (as séries de cada grupo separadas)
procedure = sample.index.str.split("|").str[1]
abs_shap.T.groupby(group_of).sum().T.groupby(procedure).mean().round(3)
```

- Com a perda Tweedie, o SHAP das árvores sai na escala do **log do custo**, e não em R$: o sinal e a
  ordem das variáveis valem; o valor não é em reais.
- A tabela por grupo de procedimento mostra, por exemplo, se as comorbidades pesam mais nas séries de
  internação do que nas de consulta.

**Retirar um grupo (TimesFM e Timestral).** Eles não são treinados na nossa base: dá para prever de
novo sem as covariáveis de um grupo e comparar o erro:

```python
COVARIATE_GROUPS = {
    "grupo da série": [f"grupo_{slug(g)}" for g in GROUPS],
    "meses desde o diagnóstico": ["meses_desde_diagnostico"],
    "idade": ["idade"],
    "sexo": ["sexo"],
    "tipo de câncer": CANCER_COLS,
}


def patient_mae_of(pred2):
    """MAE do custo total do paciente no horizonte, a partir da previsão paciente × grupo."""
    prev = to_patient(pred2).groupby("id_pessoa")["previsto"].sum().reindex(real_year.index, fill_value=0)
    return (prev - real_year).abs().mean()


# Timestral: tira do `known` os canais do grupo
base = patient_mae_of(timestral_all(y2m, END, known=known))
drop = {g: patient_mae_of(timestral_all(y2m, END, known=known[:, [i for i, c in enumerate(KNOWN_NAMES) if c not in cols], :]))
        - base for g, cols in COVARIATE_GROUPS.items()}
pd.Series(drop, name="aumento_MAE").sort_values(ascending=False)

# TimesFM: tira as mesmas covariáveis do XReg (no TimesFM, o grupo da série é uma covariável só, "grupo")
base = patient_mae_of(timesfm_x_all(y2m, END))
drop = {g: patient_mae_of(timesfm_x_all(y2m, END, drop=["grupo"] if g == "grupo da série" else cols)) - base
        for g, cols in COVARIATE_GROUPS.items()}
pd.Series(drop, name="aumento_MAE").sort_values(ascending=False)
```

- O custo até o corte não sai: é a própria série prevista.
- O `real_year` é o mesmo da seção 4.7 do tutorial 1: o real não depende do modelo.

## 9. Com as duas partes prontas: as comparações

Só depois das duas partes. Tudo sai **dos arquivos salvos** (seções 4, 5 e 7), então pode ser um
notebook novo: rodem antes as seções 0 a 2 com o `CUTOFF` e o `END` do horizonte que vão comparar.

**Parte 1 × parte 2: o montante de cada câncer × grupo.** Somando a previsão da parte 2 nos pacientes
de cada câncer, sai a mesma quantidade que a parte 1 prevê direto:

```python
MODEL, H = "lightgbm", f"{MONTHS}m"                 # o mesmo modelo e horizonte nas duas partes
pid_type = panel.index.get_level_values("id_pessoa").dtype

p1 = pd.read_parquet(f"previsoes_{MODEL}_{SCENARIO}_{H}_grupo.parquet")             # cancer, grupo, mes, previsto
p2 = pd.read_parquet(f"previsoes_{MODEL}_{SCENARIO}_{H}_paciente_grupo.parquet")    # id_pessoa, grupo, mes, previsto
p2 = p2[p2["mes"] <= END].astype({"id_pessoa": pid_type})
p2 = p2[p2["id_pessoa"].isin(cohorts[SCENARIO])]                                    # só a coorte, como a parte 1

mes_a = pa.index.get_level_values("mes")
real = pa.loc[(mes_a > CUTOFF) & (mes_a <= END), "custo"].groupby(level="id_pessoa").sum()
real.index = pd.MultiIndex.from_arrays(list(zip(*real.index.str.split("|", n=1))), names=["cancer", "grupo"])

comp = pd.DataFrame({
    "real": real,
    "parte1": p1[p1["mes"] <= END].groupby(["cancer", "grupo"])["previsto"].sum(),          # direto
    "parte2": p2.merge(cancer_long, on="id_pessoa").groupby(["cancer", "grupo"])["previsto"].sum(),  # somando
})
comp["erro_parte1_%"] = 100 * (comp["parte1"] - comp["real"]) / comp["real"]
comp["erro_parte2_%"] = 100 * (comp["parte2"] - comp["real"]) / comp["real"]
print(comp.round(1))

ax = comp[["real", "parte1", "parte2"]].plot.bar(figsize=(14, 5))
ax.set(title=f"{MODEL}, {H}: real × previsto direto × previsto somando os pacientes", ylabel="R$")
ax.figure.tight_layout()
ax.figure.savefig(f"parte1_x_parte2_{MODEL}_{H}.png", dpi=120)
comp.to_csv(f"parte1_x_parte2_{MODEL}_{H}.csv")
```

- Rodem para cada modelo e horizonte. Pronto quando dá para dizer, para o montante de cada grupo,
  qual das duas partes erra menos (o menor `|erro_parte1_%|` ou `|erro_parte2_%|`).
