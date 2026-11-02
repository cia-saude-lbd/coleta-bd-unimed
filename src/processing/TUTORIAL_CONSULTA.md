# Tutorial: consultar os dados de trajetórias com pandas

O passo a passo completo, pronto para rodar, está no notebook
[`src/analysis/04_consulta_trajetorias.ipynb`](../analysis/04_consulta_trajetorias.ipynb).
Aqui fica o resumo para consulta rápida.

> **São dados de pacientes.** Rode na **sumatra** e não salve no git notebooks com saídas.

## Onde estão os dados

```
/data/predicao-clinica/trajetorias/      processamento clínico
├── pacientes.parquet        1 linha por paciente (grupo, câncer, sentinela, sexo, idade...)
├── eventos/                 1 linha por evento, em 16 arquivos — leia a PASTA, o pandas acha o paciente
└── detalhes/                linhas originais das views: pessoa/, drg/, comorbidades/, programas/

/data/predicao-custo/procedimentos/      processamento de custo
├── pacientes.parquet        os mesmos grupos do clínico + custo_total, n_procedimentos, n_sem_valor
├── procedimentos/           1 linha por item do requisitante, com o custo de cada um
├── series/diario/, mensal/, anual/   custo de cada paciente por dia, mês e ano (mensal = soma do diário)
└── series/por_cancer_mensal.parquet, por_cancer_anual.parquet   custo de todos os pacientes de cada câncer
```

**Duas regras de ouro** (a base tem centenas de milhões de linhas): use `filters=` para ler só os
pacientes que interessam e `columns=` para ler só as colunas que vai usar.

## Receitas

```python
import pandas as pd
from pathlib import Path
FOLDER = Path("/data/predicao-clinica/trajetorias")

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

# custo: série diária de 1 paciente (base do bottom-up) e o custo de cada câncer por ano
COST = Path("/data/predicao-custo/procedimentos")
daily = pd.read_parquet(COST / "series" / "diario", filters=[("id_pessoa", "==", 196573)])
by_cancer = pd.read_parquet(COST / "series" / "por_cancer_anual.parquet")
```

## Atalho: o pacote `trajectories`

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
cost.cost_series(196573, "month")     # custo do paciente por mês (meses vazios = 0); "day", "year"
cost.cost_by_cancer("year")           # custo de todos os pacientes de cada câncer, por ano
cost.cancer_summary()                 # pacientes e custo de cada câncer no período inteiro
```

## Mais

- **O que significa cada coluna:** dica no cabeçalho das tabelas dos apps, ou
  `trajectories/domains/clinical/interface/dictionary.py` e `trajectories/domains/cost/interface/dictionary.py`.
- **Como os grupos e o tipo de câncer são definidos:** aba **Introdução** do app clínico.
