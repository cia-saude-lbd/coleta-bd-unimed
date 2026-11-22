# Dados do processamento de custo (PP1)

**Pasta no servidor sumatra:** `/data/predicao-custo/custos/`

O processamento de custo lê a **mesma view `requisitante`** do clínico, mas fica com **todos os
itens cobrados**, cada um com o seu custo em R$. A partir deles, monta o custo de cada paciente por
dia, mês e ano, que é a base da previsão da PP1. Os pacientes e a identificação de câncer são **os
mesmos do clínico** ([DADOS_CLINICO.md](DADOS_CLINICO.md)).

- **Período:** atendimentos de 01/01/2015 em diante. Os dados vão até 06/2025, então 2025 é parcial.
- **Pacientes:** todos os beneficiários com algum item. A coluna `grupo` separa os de interesse.

```
custos/
├── procedimentos/bucket=00.parquet ... bucket=15.parquet   1 linha por item cobrado, com o custo
├── series/
│   ├── diario/bucket=BB.parquet      custo de cada paciente por DIA
│   ├── mensal/bucket=BB.parquet      ... por MÊS (= soma do diário)
│   ├── anual/bucket=BB.parquet       ... por ANO (= soma do mensal)
│   ├── por_cancer_mensal.parquet     todos os pacientes de cada câncer somados, por mês
│   └── por_cancer_anual.parquet      ... por ano
├── pacientes.parquet                 1 linha por paciente
├── detalhes/pessoa|drg|comorbidades|programas/bucket=BB/
├── manifesto.json                    regras usadas, meses processados, totais
└── qualidade.json                    quantas linhas cada etapa descartou
```

As pastas que começam com `_` e o `_regras.json` são intermediários e podem ser ignorados.

---

## 1. Buckets

Os procedimentos, as séries por paciente e os detalhes estão divididos em **16 partes**:
`bucket = id_pessoa % 16`.

- Cada paciente está inteiro em um único bucket, e é o mesmo bucket do clínico e do impacto.
- Cada arquivo é ordenado por paciente e data. Leia um bucket por vez e use `filters` para um paciente.
- As séries por câncer e `pacientes.parquet` são um arquivo só.

---

## 2. A limpeza: o que muda em relação ao clínico

As etapas 1 a 7 são **as mesmas do clínico** (seção 3 de [DADOS_CLINICO.md](DADOS_CLINICO.md)):
linhas idênticas, paciente inválido, datas placeholder ou inválidas, fora do período e placeholders
de texto. As diferenças são estas:

| Clínico | Custo |
|---|---|
| só consulta, serviço complementar, honorário e o que é oncológico | **todos os itens**, inclusive material, medicamento, taxa e diária |
| repetições da mesma chave viram um evento | **cada cobrança conta**: nada é colapsado |
| refaturamento em outro mês: fica o 1º | **cada cobrança conta**: nada é removido |
| sem valor | cada item tem o seu `custo` |

Contadores próprios no `qualidade.json`: `procedimentos_gerados` e `procedimentos_sem_valor`.

---

## 3. `procedimentos/`: 1 linha por item cobrado

Cada bucket é ordenado por `id_pessoa`, `data` e `rotulo`.

| Coluna | Origem (`requisitante.`) | Direto ou calculado | Observações |
|---|---|---|---|
| `id_pessoa`, `data`, `id_solic` | `id_pessoa_cliente`, `dat_atendimento`, `id_solic` | direto | como no clínico |
| `cod_prod_med`, `procedimento`, `tipo` | `cod_prod_med`, `dsc_prod_med`, `dsc_tipo_prod_med` | direto | como no clínico |
| `rotulo`, `oncologico` | descrição, tipo e especialidade | **calculado** | as mesmas regras do clínico |
| `categoria` | `rotulo` | **calculado** | o rótulo juntado em 8 grupos (tabela abaixo) |
| `custo` | `vlr_unid_proced` | direto | **valor do item em R$**. A view do requisitante não tem quantidade: cada linha é um item. **Vazio quando a view traz -1 ou 0** (sem valor), nunca negativo |
| `tipo_atendimento` | `dsc_tipo_atendimento` | direto | ambulatorial, hospitalar ou pronto atendimento |
| `local_atendimento` | `dsc_tipo_local_atend` | direto | local do atendimento; "INTERNACAO EM HOSPITAL" identifica a internação no impacto |
| `tipo_registro` | `cod_tipo_registro` | direto | código do tipo de registro |
| `cid` | `id_diag_cid` | direto | CID da linha, normalizado (sem ponto). Pouco preenchido |
| `id_prestador` | `id_pessoa_prestador_req` | direto | o profissional que pediu (-1 = sem prestador) |
| `especialidade` | `nom_especialidade_prestador_req` | direto | especialidade de quem pediu |
| `tipo_prestador` | `dsc_tipo_prestador_req` | direto | tipo de quem pediu (médico cooperado, hospital...) |
| `competencia_mes` | a pasta do mês | direto | mês de faturamento (`AAAA-MM`) da linha |

### A coluna `categoria`

São os "grupos de grupos" da tarefa 2. Cada rótulo cai em uma de 8 categorias. A regra fica em
`LABEL_CATEGORIES`, em [rules.py](trajectories/config/rules.py). É a mesma coluna nos eventos do
clínico e na tabela `procedimentos.parquet` do impacto.

| Categoria | Rótulos |
|---|---|
| consultas ambulatoriais | consulta (com qualquer especialidade, `consulta: ...`), fisioterapia, psicologia, urgencia |
| exames laboratoriais | anatomopatologico, biopsia, hemograma, glicemia, psa, marcador tumoral, cultura, urina, hemoterapia e os demais exames de laboratório |
| exames de imagem | tomografia, ressonancia, ultrassom, raio-x, mamografia, colonoscopia, endoscopia, broncoscopia |
| procedimentos oncologicos | quimioterapia, radioterapia, medicina nuclear |
| internacao | internacao |
| cirurgias | cirurgia e procedimentos |
| outros exames | exame cardiaco, ecocardiograma, funcao pulmonar |
| servicos complementares | **todo** `outros: <tipo>` (material, medicamento, taxa, serviço complementar...) |

A categoria depende só do rótulo. Por isso, mudar as categorias **não exige reprocessar**:

```bash
poetry run python src/processing/main.py cost categories       # procedimentos, bucket por bucket
poetry run python src/processing/main.py clinical categories   # eventos do clínico
poetry run python src/processing/main.py impact categories     # procedimentos.parquet do impacto
```

O comando não lê as views e não mexe em pacientes nem em séries. Ele imprime quantos procedimentos
caíram em cada categoria. O processamento completo (`process`, com ou sem `--force`) também
grava a coluna. As categorias usadas ficam no `manifesto.json`, em `categorias_rotulo`.

---

## 4. `series/`: custo por paciente e período

Calculadas a partir de `procedimentos/`, de baixo para cima: o diário soma os itens do dia, o mensal
soma o diário e o anual soma o mensal.

| Coluna | O que é |
|---|---|
| `id_pessoa` | paciente |
| `dia` (diário), `mes` (mensal, o 1º dia do mês) ou `ano` (anual) | o período |
| `custo` | soma do custo dos itens **com valor** no período (R$). Os sem valor contam 0 |
| `custo_oncologico` | a parte do `custo` que vem de itens oncológicos |
| `n_procedimentos` | itens cobrados no período (com e sem valor) |
| `n_sem_valor` | itens sem valor (não entram no `custo`) |

- **Só existem os períodos com algum procedimento.** Para uma série temporal, complete os outros
  períodos com 0.
- `por_cancer_mensal.parquet` e `por_cancer_anual.parquet` têm as mesmas medidas, somadas por
  `cancer` (`pulmao`, `prostata`, `colorretal` e `3 cânceres`). A coluna `n_pacientes` conta os
  pacientes com algum procedimento no período. Quem tem dois cânceres entra nos dois, mas na linha
  `3 cânceres` conta uma vez só.

---

## 5. `pacientes.parquet` e `detalhes/`

Iguais aos do clínico (seções 5 e 6 de [DADOS_CLINICO.md](DADOS_CLINICO.md)): cadastro, DRG, CID,
comorbidades, câncer, sentinela e grupo. A única diferença é o resumo das linhas, que no custo é
este:

| Coluna | Como é calculada |
|---|---|
| `n_procedimentos` | nº de itens cobrados do paciente |
| `n_dias_com_procedimento` | nº de datas diferentes com algum item |
| `primeiro_procedimento`, `ultimo_procedimento` | data do 1º e do último item |
| `custo_total` | soma do custo de todos os itens com valor, no período inteiro (vazio se nenhum tem valor) |
| `n_sem_valor` | itens sem valor |
| `primeiro_onco_data`, `primeiro_onco_evento` | data e rótulo do 1º item oncológico |

O 1º item oncológico do custo pode cair numa data diferente do 1º evento oncológico do clínico,
porque o custo tem mais tipos de item. Por isso a `sentinela_data` pode diferir em alguns pacientes.

---

## 6. Limitações conhecidas

- **Material, medicamento, taxa, diária e gabarito não têm valor** nas views (`vlr_unid_proced` = -1
  em 100% dessas linhas). O `custo` é o custo **conhecido**: sobretudo honorários e serviços
  complementares. Medicamentos (inclusive quimioterapia) e diárias não entram. Só ~41% das cobranças
  têm valor. Não some nem impute esses itens sem combinar antes.
- `custo_total` do paciente cobre todo o período dos dados. Para a previsão, use as séries.

---

## 7. Como ler (Python + pandas)

```python
import pandas as pd

CUSTOS = "/data/predicao-custo/custos"

# custo mensal de 1 paciente
pid = 12345
mensal = pd.read_parquet(f"{CUSTOS}/series/mensal/bucket={pid % 16:02d}.parquet",
                         filters=[("id_pessoa", "==", pid)])

# os itens cobrados desse paciente, só alguns campos
proc = pd.read_parquet(f"{CUSTOS}/procedimentos/bucket={pid % 16:02d}.parquet",
                       columns=["data", "procedimento", "rotulo", "custo"],
                       filters=[("id_pessoa", "==", pid)])

# custo de todos os pacientes de cada câncer, por mês
por_cancer = pd.read_parquet(f"{CUSTOS}/series/por_cancer_mensal.parquet")
```

O passo a passo para preparar a previsão está em [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md).
