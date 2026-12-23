# Processamento — pacientes com câncer de pulmão, próstata e colorretal

Dois processamentos sobre as mesmas views, com a **mesma identificação de pacientes** (DRG + CID),
cada um com sua interface:

| Processamento | Lê | Grava | Interface |
|---|---|---|---|
| **clinical** | view `requisitante` | `eventos/` em `TRAJETORIAS_PASTA` (sumatra: `/data/predicao-clinica/trajetorias`) | trajetória de eventos, **Sankey** antes do diagnóstico |
| **cost** | view `requisitante` (todos os itens) | `procedimentos/` e `series/` em `CUSTOS_PASTA` (sumatra: `/data/predicao-custo/custos`) | **custo por câncer** ao longo do tempo, custo de cada paciente por dia, mês e ano |

Os dois leem a **mesma view (requisitante)**. O clínico fica só com os itens clínicos e oncológicos e
colapsa repetições; o custo fica com **todos os itens**, cada cobrança contando, e o custo de cada um,
**corrigido pela inflação** (IPCA geral, base 01/2015; o valor da view fica em `custo_tabela`).
A view executante só é lida para achar o CID de câncer.

> Os nomes no código (pastas, módulos, classes, funções, variáveis, comandos) são em inglês. Ficam em
> português os comentários e docstrings, o que o usuário vê (textos dos apps e dicionários de
> colunas) e o que já está gravado no servidor (nomes de arquivos, pastas, colunas e chaves do
> `manifesto.json`), para não quebrar processamentos existentes.

## Instalação (Poetry)

Dependências ficam no `pyproject.toml` da raiz do repositório.

```bash
poetry install                       # processamento + testes
poetry install --with extraction     # + boto3 (src/extraction)
poetry install --with analysis       # + matplotlib/ipykernel (src/analysis)
```

## Uso

```bash
poetry run python src/processing/main.py clinical process                  # detecta a pasta das views
poetry run python src/processing/main.py clinical process --patients-only  # só pacientes/detalhes
poetry run python src/processing/main.py clinical quality                  # o que foi descartado e por quê
poetry run python src/processing/main.py clinical app                      # app clínico (Streamlit)
poetry run python src/processing/main.py cost process                      # mesmas opções do clinical
poetry run python src/processing/main.py cost categories                   # refaz só a coluna categoria (rápido)
poetry run python src/processing/main.py cost series                       # refaz só as séries, com a inflação (rápido)
poetry run python src/processing/main.py clinical categories               # o mesmo nos eventos
poetry run python src/processing/main.py impact categories                 # o mesmo em procedimentos.parquet do impacto
poetry run python src/processing/main.py cost quality
poetry run python src/processing/main.py cost app                          # app de custo (Streamlit)
poetry run python src/processing/main.py cost embeddings                   # grupos de procedimentos (embeddings)
poetry run pytest                                                           # testes
```

- `process` é **retomável** (mês já feito é pulado).
- `--patients-only` refaz só pacientes, detalhes e (no custo) as séries a partir das linhas já
  gravadas — basta quando mudam regras de câncer (DRG/CID) ou o formato dessas tabelas.
- `categories` (clinical, cost e impact) refaz só a coluna `categoria` (os 10 grupos de grupos dos
  rótulos, `LABEL_CATEGORIES` em `rules.py`). Basta quando mudam as categorias: não lê as views. O
  `process` completo também grava a coluna.
- `cost inflation` refaz só o custo corrigido pela inflação (`INFLATION_INDEX` e `INFLATION_BASE_MONTH`
  em `rules.py`): o `custo` dos procedimentos (= `custo_tabela` × fator do mês), o `custo_total` dos
  pacientes e as séries. Basta quando muda a inflação: não lê as views. Depois, rode o `impact process`
  de novo. O `process` completo também grava o custo corrigido.
- `--force` reprocessa tudo — obrigatório quando mudam as regras das linhas (rótulos, tipos de item,
  padrões oncológicos, período).

## Embeddings dos procedimentos (aba Grupos de procedimentos)

Sugestão do orientador: cada **código de procedimento** vira um vetor a partir da descrição (embedding),
os vetores são agrupados e projetados em 2D. O app de custo mostra, fora das seções (ao lado da Limpeza
dos dados), a aba **Grupos de procedimentos** com **dois gráficos dos mesmos pontos**, um embaixo do outro: 1) cor = o
grupo que o modelo achou (com os seletores de modelo e agrupamento); 2) cor = a categoria das regras dos
rótulos. Clicar na
legenda esconde ou mostra um grupo ou uma categoria. Tamanho da bolota = preço unitário, custo total, nº
de itens ou de pacientes. Uma tabela embaixo lista os que **destoam** (preço muito acima do dos outros
códigos do mesmo grupo).

Cada rodada grava **um mapa por modelo × agrupamento**. Rode quantos modelos e agrupamentos quiser, de
uma vez (`--model minilm e5 --clustering kmeans bertopic`) ou em rodadas separadas: os mapas se
acumulam (rodar de novo a mesma combinação só substitui a dela). Sem `--clustering`, grava os dois. No
app, os seletores **Modelo de embedding** e **Agrupamento** mostram só o que foi rodado, e a caixa
*Comparar os mapas* põe todos lado a lado.

| `--model` | o que é | baixa na 1ª vez |
|---|---|---|
| `minilm` (padrão) | `paraphrase-multilingual-MiniLM-L12-v2` (sentence-transformers) | ~470 MB |
| `mpnet` | `paraphrase-multilingual-mpnet-base-v2`, a versão maior do mesmo | ~1,1 GB |
| `e5` | `intfloat/multilingual-e5-base` | ~1,1 GB |
| `bge-m3` | `BAAI/bge-m3` (o mais forte e o mais lento em CPU) | ~2,3 GB |
| `tfidf` | pedaços de 3 a 5 letras da descrição, sem rede | nada |
| outro nome | qualquer modelo do sentence-transformers (ex.: `neuralmind/...`) | depende |

Todos são multilíngues (entendem português); nenhum é médico.

| `--clustering` | como agrupa | nome do grupo |
|---|---|---|
| `kmeans` | número de grupos fixo (`--clusters`, 30); todo código cai num grupo | a descrição do código mais perto do centro (um exemplo) |
| `bertopic` (o principal) | **acha os grupos sozinho** (UMAP + HDBSCAN); quem não se encaixa fica no grupo 0, "sem tópico" | as palavras típicas do grupo (c-TF-IDF) |

O **desenho 2D é um só por modelo** (UMAP dos vetores) e serve aos dois agrupamentos: trocar KMeans por
BERTopic só muda as cores; os pontos ficam parados.

No `bertopic`: `--min-topic-size` (30) é o menor grupo (maior = menos grupos e mais "sem tópico");
`--topics N` junta os grupos parecidos até N.

```bash
poetry install --with embeddings                     # scikit-learn, sentence-transformers, bertopic
poetry run python src/processing/main.py cost embeddings                  # minilm, os dois agrupamentos
poetry run python src/processing/main.py cost embeddings --model minilm e5 --clustering kmeans bertopic
poetry run python src/processing/main.py cost embeddings --model bge-m3 --clustering bertopic --min-topic-size 50
poetry run python src/processing/main.py cost embeddings --model tfidf                    # sem baixar modelo
```

- **Só pacientes com câncer:** entram só os códigos usados nos pacientes com câncer, e o preço, o custo,
  os itens e os pacientes de cada código vêm só dos itens deles. No app, **Câncer** escolhe os 3 juntos
  ou um só (pulmão, próstata, colorretal): ficam os códigos daquele câncer, com o custo, os itens e os
  pacientes dele. Os grupos são feitos com os 3 juntos (a descrição de um código não muda com o câncer).
- O mapa abre só com os **códigos com preço** (a caixa *Só códigos com preço* mostra os outros).
- Lê os procedimentos já gravados do custo (não lê as views) e grava
  `embeddings/<modelo>_<agrupamento>/procedimentos.parquet` (1 linha por código), `por_cancer.parquet`
  (os números de cada código em cada câncer) e `manifesto.json` na pasta de custos. Os vetores de cada modelo são calculados uma vez e servem aos dois agrupamentos. Rodar
  de novo a mesma combinação substitui o mapa dela; as outras ficam. O app só lê.
- Rode de novo depois de um `cost process`: os mapas não se refazem sozinhos.

## Consultar os dados

Passo a passo em Python: [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](../../docs/TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md) ou, pronto para rodar, o
notebook [`src/analysis/04_consulta_trajetorias.ipynb`](../analysis/04_consulta_trajetorias.ipynb).

## Rodando no servidor (sumatra)

As pastas vêm do `.env` da raiz do repositório (o mesmo da coleta; modelo em `.env.example`):

```bash
DATA_DIR="/data/predicao-custo/views"                       # onde estão as views baixadas
TRAJETORIAS_PASTA="/data/predicao-clinica/trajetorias"      # clinical
CUSTOS_PASTA="/data/predicao-custo/custos"                  # cost
```

```bash
cd ~/coleta-bd-unimed && git pull
poetry install

# longos: rode em tmux/nohup; se cair, rode de novo que ele retoma do último mês
nohup poetry run python src/processing/main.py clinical process > clinical.log 2>&1 &
nohup poetry run python src/processing/main.py cost process > cost.log 2>&1 &
tail -f cost.log
```

Uma variável exportada no terminal tem prioridade sobre o `.env`. Os apps abrem só em `localhost`
(no servidor, use túnel SSH).

## Arquitetura

O que é dos dois processamentos fica em `core/`; o que é de um só, na pasta dele em `domains/`; a
configuração (regras e caminhos) é uma só, em `config/`. Um processamento novo entra como mais uma pasta
em `domains/`.

```
src/processing/
├── main.py                          entrada única (chama trajectories/cli.py)
├── trajectories/
│   ├── cli.py                       main.py clinical|cost process|quality|app
│   ├── config/                      ÚNICA para os dois processamentos
│   │   ├── rules.py                 rótulos, oncológico, câncer por DRG e CID, grupos, tipos de item
│   │   ├── config.py                Config("clinical" | "cost"): view, pastas, período, assinatura
│   │   └── storage.py               o que é gravado e onde (colunas + caminhos)
│   ├── core/                        REUTILIZADO pelos dois
│   │   ├── pipeline.py              PipelineBase: rows → consolidation → patients → details
│   │   ├── build/
│   │   │   ├── source.py            leitura das views baixadas
│   │   │   ├── quality.py           placeholders -> nulo, colunas sem informação, QualityReport
│   │   │   ├── rows.py              limpeza básica das linhas e Labeler (rótulos)
│   │   │   ├── cancer.py            DrgCancerClassifier, CidCancerClassifier, SentinelDetector
│   │   │   ├── comorbidities.py     ComorbidityBuilder: view -> comorbidades e programas
│   │   │   └── patients.py          dimensões (pessoa, DRG, CID, comorbidades) e PatientBuilder
│   │   ├── query/
│   │   │   ├── repository.py        TrajectoryRepository + Trajectory
│   │   │   └── cleaning.py          CleaningSummary: funil da limpeza, dimensões, grupos
│   │   └── interface/
│   │       └── cleaning.py          aba "Limpeza dos dados" (a mesma nos dois apps)
│   └── domains/                     UM POR PROCESSAMENTO
│       ├── clinical/                requisitante -> eventos
│       │   ├── pipeline.py          ClinicalPipeline
│       │   ├── build/events.py      eventos clínicos, deduplicação, resumo por paciente
│       │   ├── query/               sankey.py, cleaning.py
│       │   └── interface/           app.py, intro.py, dictionary.py
│       └── cost/                    requisitante -> procedimentos e custo
│           ├── pipeline.py          CostPipeline (grava as séries depois dos pacientes)
│           ├── build/               procedures.py (todos os itens, custo), inflation.py (custo corrigido), series.py (custo por dia/mês/ano/câncer),
│           │                        drug_prices/ (preço público e imputação do custo de medicamento e material)
│           ├── query/               repository.py (CostRepository, CostTrajectory), cleaning.py
│           └── interface/           app.py, intro.py, dictionary.py, embeddings.py, drug_prices.py (aba Medicamentos e materiais)
└── tests/                           base sintética (conftest) + testes de cada parte e dos dois apps
```

Uso como biblioteca:

```python
from trajectories.core.query.repository import TrajectoryRepository
from trajectories.domains.cost.query.repository import CostRepository
clinical = TrajectoryRepository("/data/predicao-clinica/trajetorias")
cost = CostRepository("/data/predicao-custo/custos")
clinical.trajectory(123456)                   # eventos em ordem + metadados
cost.cost_series(123456, "day")               # custo do paciente por dia ("month", "year")
cost.cost_by_cancer("year")                   # custo de todos os pacientes de cada câncer
cost.imputation()                             # resultado da imputação de medicamento e material (`cost impute`)
```

## O que é salvo

Pastas, buckets e colunas de cada processamento (de onde vem cada coluna e o que foi limpo), para quem
vai acessar os dados: [DADOS_CLINICO.md](DADOS_CLINICO.md), [DADOS_CUSTO.md](DADOS_CUSTO.md) e
[DADOS_IMPACTO.md](DADOS_IMPACTO.md).

| Arquivo | Conteúdo |
|---|---|
| `eventos/bucket=BB.parquet` (clinical) | 1 linha por evento clínico, ordenado por paciente e data; `rotulo` e `categoria` (grupo de grupos do rótulo) |
| `procedimentos/bucket=BB.parquet` (cost) | 1 linha por item cobrado: `custo` (= `custo_tabela` × o fator da inflação do mês), `custo_tabela` (= `vlr_unid_proced`; o requisitante não tem quantidade; vazio sem valor), `oncologico`, `rotulo`, `categoria` (grupo de grupos do rótulo), `tipo_atendimento`, `local_atendimento`, `cid`, `especialidade`… |
| `series/diario/`, `series/mensal/`, `series/anual/` (cost) | custo de cada paciente por dia/mês/ano: `custo`, `custo_oncologico`, `n_procedimentos`, `n_sem_valor` (só períodos com procedimento). **Bottom-up:** o diário sai dos procedimentos, o mensal é a soma do diário e o anual a soma do mensal. O procedimento de cada cobrança, com o seu custo e o CID, está em `procedimentos/` |
| `series/por_cancer_mensal.parquet`, `_anual` (cost) | o mesmo somado por câncer (pulmão, próstata, colorretal e os 3 juntos), com `n_pacientes` |
| `pacientes.parquet` | 1 linha por paciente: resumo das linhas, cadastro, DRG, CID, comorbidades, `tipo_cancer`, `fonte_cancer` (drg/cid/drg+cid), `sentinela_data`/`_origem`/`_evento`, `grupo`, idades |
| `detalhes/<tabela>/bucket=BB/` | por paciente: `pessoa`, `drg`, `comorbidades`, `programas` (consulta: `repo.detail(tabela, id)`) |
| `qualidade.json` | tudo o que foi descartado/colapsado e colunas removidas |
| `manifesto.json` | regras usadas (assinatura), competências, totais, grupos |
| `_cache/` | pré-cálculos do app (base do Sankey); pode apagar |

Rodando sobre a **amostra**, a saída vai para `data/processamento/amostra/` e nunca sobrescreve o
processamento real.

## Regras e decisões

- **Quem tem câncer (os dois processamentos):** DRG **ou** CID de pulmão, próstata ou colorretal,
  por paciente — quem tem os dois conta uma vez só (`fonte_cancer` = `drg+cid`).
  - DRG: descrição do grupo DRG (aproximação por sistema do corpo).
  - CID: `id_diag_cid` das views requisitante e executante (`cod_cid` vem vazio). Pulmão C34, D02.2,
    D38.1 · próstata C61, D07.5, D40.0 · colorretal C18–C21, D01.0–D01.3, D37.3–D37.5. Outros CIDs de
    neoplasia (metástase inclusive) só marcam `cid_outro_cancer`.
- **Sentinela:** o que vier primeiro entre o 1º CID de câncer e o 1º evento oncológico
  (`sentinela_origem`). Grupos: `cancer_com_sentinela`, `cancer_sem_sentinela` (só DRG, sem data de sentinela), `onco_sem_diagnostico`
  (evento oncológico sem DRG nem CID dos 3), `sem_sinal_cancer`.
- **Eventos (clinical):** itens clínicos (consulta, serviço complementar, honorário) e tudo que é
  oncológico; duplicatas colapsadas (mesma chave; refaturamento entre competências).
- **Procedimentos (cost):** todos os itens do requisitante; cada cobrança conta (sem colapsar, nem
  refaturamento); só linha idêntica repetida na view é descartada.
- **Custo por câncer:** todo o custo dos pacientes de cada câncer, em qualquer data. Quem tem dois
  tipos entra nos dois; na linha "3 cânceres", uma vez só.

## Limitações conhecidas

- **Sem valor para material, medicamento, taxa, diária e gabarito**: `vlr_unid_proced` vem -1 em 100%
  dessas linhas, nas duas views. O custo de medicamentos (quimioterapia inclusive) e de internação
  não está nos dados; o custo fica vazio nesses itens e `n_sem_valor` conta quantos são.
- O CID existe em ~19% das linhas do requisitante e ~41% do executante; quase nunca no ambulatório.
- DRG só existe para quem internou.
- Na amostra local as views são recortes independentes: poucos pacientes aparecem em mais de uma view.
