# Tutorial: consultar os dados de trajetórias com pandas

O passo a passo completo, pronto para rodar, está no notebook
[`src/analise/04_consulta_trajetorias.ipynb`](../analise/04_consulta_trajetorias.ipynb).
Aqui fica o resumo para consulta rápida.

> **São dados de pacientes.** Rode na **sumatra** e não salve no git notebooks com saídas.

## Onde estão os dados

```
/data/predicao-clinica/trajetorias/
├── pacientes.parquet        1 linha por paciente (grupo, câncer, sentinela, sexo, idade...)
├── eventos/                 1 linha por evento, em 16 arquivos — leia a PASTA, o pandas acha o paciente
└── detalhes/                linhas originais das views: pessoa/, endereco/, drg/, comorbidades/
```

**Duas regras de ouro** (a base tem centenas de milhões de eventos): use `filters=` para ler só os
pacientes que interessam e `columns=` para ler só as colunas que vai usar.

## Receitas

```python
import pandas as pd
from pathlib import Path
PASTA = Path("/data/predicao-clinica/trajetorias")

# pacientes (só as colunas necessárias)
pacientes = pd.read_parquet(PASTA / "pacientes.parquet",
                            columns=["id_pessoa", "grupo", "tipo_cancer", "sentinela_data", "n_eventos"])

# eventos de 1 paciente
ev = pd.read_parquet(PASTA / "eventos", filters=[("id_pessoa", "==", 196573)])

# ficha de 1 paciente numa view (pessoa, endereco, drg ou comorbidades)
drg = pd.read_parquet(PASTA / "detalhes" / "drg", filters=[("id_pessoa", "==", 196573)])

# eventos de um grupo (ex.: câncer de pulmão), só algumas colunas
ids = pacientes.loc[(pacientes["grupo"] == "cancer")
                    & pacientes["tipo_cancer"].fillna("").str.contains("pulmao"), "id_pessoa"].tolist()
ev = pd.read_parquet(PASTA / "eventos", filters=[("id_pessoa", "in", ids)],
                     columns=["id_pessoa", "data", "rotulo", "valor_unitario"])

# meses em relação ao diagnóstico (-1 = nos 30 dias antes; 0 = do sentinela a 30 dias depois)
ev = ev.merge(pacientes[["id_pessoa", "sentinela_data"]], on="id_pessoa")
ev["mes_relativo_sentinela"] = ((ev["data"] - ev["sentinela_data"]).dt.days // 30.4375).astype("Int64")

# base inteira: um arquivo por vez (cada paciente está inteiro num só arquivo)
partes = [pd.read_parquet(a, columns=["id_pessoa", "rotulo"]).groupby("rotulo")["id_pessoa"].nunique()
          for a in sorted((PASTA / "eventos").glob("bucket=*.parquet"))]
pacientes_por_rotulo = pd.concat(partes).groupby(level=0).sum()
```

## Atalho: o pacote `trajetorias`

As mesmas leituras existem prontas no pacote que o app usa (kernel do `.venv` do projeto,
`poetry install --with analise`):

```python
from trajetorias.consulta.repositorio import RepositorioTrajetorias
repo = RepositorioTrajetorias(PASTA)
repo.pacientes()                     # pacientes.parquet
repo.eventos_paciente(196573)        # eventos de 1 paciente
repo.trajetoria(196573).relativa()   # eventos + mes_relativo_sentinela
repo.detalhe("drg", 196573)          # ficha de uma view
repo.coorte("cancer", "pulmao")      # ids de um grupo
repo.eventos_de(ids, columns=[...])  # eventos de um grupo
```

## Mais

- **O que significa cada coluna:** dica no cabeçalho das tabelas do app, ou
  `trajetorias/interface/dicionario.py`.
- **Como os grupos e o tipo de câncer são definidos:** aba **Introdução** do app.
