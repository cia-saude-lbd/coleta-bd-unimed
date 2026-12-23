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
├── inflacao.parquet                  o fator da inflação de cada mês (custo = (custo_tabela + custo_impu_med_mat) × fator)
├── precos_publicos/                  preço público de cada código de medicamento e material (seção 6.1)
├── imputacao/                        a quantidade da executante e o manifesto da imputação (seção 6.1)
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
| `categoria` | `rotulo` | **calculado** | o rótulo juntado em 10 grupos (tabela abaixo) |
| `custo` | (`vlr_unid_proced` + imputado) × fator do mês | **calculado** | **custo do item em R$, corrigido pela inflação** (abaixo, *A inflação*): (`custo_tabela` + `custo_impu_med_mat`) × o fator do mês do atendimento. É o custo usado em tudo (pacientes, séries, impacto) |
| `custo_tabela` | `vlr_unid_proced` | direto | **valor de tabela do item em R$**, como veio da view (o mesmo de 2015 a 2025). A view do requisitante não tem quantidade: cada linha é um item. **Vazio quando a view traz -1 ou 0** (sem valor), nunca negativo; aí o `custo` também fica vazio (a não ser que o item ganhe `custo_impu_med_mat`) |
| `custo_impu_med_mat` | preço público × `qtd_impu_med_mat` | **calculado** | **custo imputado** de medicamento e material, na escala do `custo_tabela` (jan/2015). Vazio até rodar `cost impute`, nos outros tipos e nos códigos sem preço público (seção 6.1) |
| `qtd_impu_med_mat` | `executante.qtd_producao_item` | **calculado** | só em medicamento e material: a **quantidade usada** no custo imputado. A da executante (dividida entre as linhas do requisitante do mesmo item) ou **1** quando ela não serve (o item não ligou, ou é cobrado em fração). Vazio nos outros tipos |
| `qtd_veio_da_executante` | — | **calculado** | só em medicamento e material: **True** = `qtd_impu_med_mat` é a quantidade da executante; **False** = o padrão, 1. Vazio nos outros tipos |
| `tipo_atendimento` | `dsc_tipo_atendimento` | direto | ambulatorial, hospitalar ou pronto atendimento |
| `local_atendimento` | `dsc_tipo_local_atend` | direto | local do atendimento; "INTERNACAO EM HOSPITAL" identifica a internação no impacto |
| `tipo_registro` | `cod_tipo_registro` | direto | código do tipo de registro |
| `cid` | `id_diag_cid` | direto | CID da linha, normalizado (sem ponto). Pouco preenchido |
| `id_prestador` | `id_pessoa_prestador_req` | direto | o profissional que pediu (-1 = sem prestador) |
| `especialidade` | `nom_especialidade_prestador_req` | direto | especialidade de quem pediu |
| `tipo_prestador` | `dsc_tipo_prestador_req` | direto | tipo de quem pediu (médico cooperado, hospital...) |
| `competencia_mes` | a pasta do mês | direto | mês de faturamento (`AAAA-MM`) da linha |

### A coluna `categoria`

São os "grupos de grupos" da tarefa 2. Cada rótulo cai em uma de 10 categorias. A regra fica em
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
| servicos complementares | `outros: <tipo>` (taxa, diária, gabarito, serviço complementar...), menos medicamento e material |
| medicamentos | `outros: medicamento` |
| materiais | `outros: material` |

A categoria depende só do rótulo. Por isso, mudar as categorias **não exige reprocessar**:

```bash
poetry run python src/processing/main.py cost categories       # procedimentos, bucket por bucket
poetry run python src/processing/main.py clinical categories   # eventos do clínico
poetry run python src/processing/main.py impact categories     # procedimentos.parquet do impacto
```

O comando não lê as views e não mexe em pacientes nem em séries. Ele imprime quantos procedimentos
caíram em cada categoria. O processamento completo (`process`, com ou sem `--force`) também
grava a coluna. As categorias usadas ficam no `manifesto.json`, em `categorias_rotulo`.

### A inflação: `custo` e `custo_tabela`

O preço de cada código na view é de tabela, **o mesmo de 2015 a 2025** (a consulta 10101012 vale
R$ 113,04 em todos os anos). Segundo a Unimed, a tabela não foi corrigida, mas o pagamento sim. Por isso
o `custo` de cada item é o valor de tabela levado aos preços do mês do atendimento:

```
custo      = custo_tabela × fator do mês
fator(mês) = índice(mês) ÷ índice(mês-base)
```

- **Índice:** o IPCA do IBGE, índice geral (a inflação oficial). A variação mensal fica em
  [ipca_mensal.csv](trajectories/config/ipca_mensal.csv), de 01/2015 a 12/2025. A fonte é o SIDRA do
  IBGE (tabelas 1419 e 7060, variável 63), e o índice geral é igual à série 433 do Banco Central.
- **Mês-base:** 01/2015, o 1º mês dos dados: o preço de tabela vale para 01/2015 (fator 1) e cresce com
  a inflação depois. Trocar o mês-base só multiplica tudo por uma constante: o crescimento entre dois
  meses é sempre o do índice.
- **Tudo usa o corrigido:** o `custo_total` dos pacientes, as séries, o custo por câncer, o impacto dos
  prestadores (nas duas visões, [DADOS_IMPACTO.md](DADOS_IMPACTO.md)) e o custo total dos embeddings. Só
  o preço unitário dos embeddings usa o `custo_tabela` (é o preço fixo de cada código).
- **A tabela usada** fica em `inflacao.parquet`, 1 linha por mês: `mes`, `indice` (a coluna de
  ipca_mensal.csv usada), `variacao_mensal` (%) e `fator`. O índice e o mês-base também ficam no
  `manifesto.json`, em `inflacao`.

Exemplo: uma consulta de R$ 113,04 na tabela, feita em 06/2024, custa 113,04 × 1,689 = **R$ 190,91**.

Com o IPCA geral e o mês-base 01/2015, o custo de cada ano fica multiplicado, em média, por:

| Ano | IPCA no ano | Fator médio |
|---|---|---|
| 2015 | 10,67% | 1,049 |
| 2016 | 6,29% | 1,140 |
| 2017 | 2,95% | 1,180 |
| 2018 | 3,75% | 1,223 |
| 2019 | 4,31% | 1,268 |
| 2020 | 4,52% | 1,309 |
| 2021 | 10,06% | 1,418 |
| 2022 | 5,79% | 1,549 |
| 2023 | 4,62% | 1,621 |
| 2024 | 4,83% | 1,691 |
| 2025 (até 06) | | 1,776 |

O ipca_mensal.csv traz também componentes de saúde do IPCA, para comparar ou trocar o índice. Entre
01/2015 e 05/2025, cada um cresceu:

| Coluna | O que é (código do IBGE) | Crescimento 01/2015 a 05/2025 |
|---|---|---|
| `ipca` | índice geral (7169), **o usado** | 77,5% |
| `ipca_saude` | 6. Saúde e cuidados pessoais (7660) | 93,4% |
| `ipca_servicos_saude` | 62. Serviços de saúde (7683), inclui plano de saúde | 117,7% |
| `ipca_servicos_medicos` | 6201. Serviços médicos e dentários (7684) | 80,8% |
| `ipca_lab_hospitalar` | 6202. Serviços laboratoriais e hospitalares (7690) | 70,2% |
| `ipca_farmaceuticos` | 6101. Produtos farmacêuticos (7662) | 79,2% |

O índice e o mês-base ficam em `INFLATION_INDEX` e `INFLATION_BASE_MONTH`, em
[rules.py](trajectories/config/rules.py). Mudar um deles **não exige reprocessar**:

```bash
poetry run python src/processing/main.py cost inflation   # refaz só o custo corrigido
```

O comando regrava o `custo` dos procedimentos a partir do `custo_tabela`, o `custo_total` dos pacientes,
as séries, o `inflacao.parquet` e o manifesto. Num processamento de antes da inflação, o `custo` gravado
é o de tabela e vira o `custo_tabela`. Ele não lê as views nem mexe no resto. Depois dele, rode de novo
o `impact process` (as linhas do recebedor já lidas são mantidas) e, se quiser, o `cost embeddings`.

---

## 4. `series/`: custo por paciente e período

Calculadas a partir de `procedimentos/`, de baixo para cima: o diário soma os itens do dia, o mensal
soma o diário e o anual soma o mensal.

| Coluna | O que é |
|---|---|
| `id_pessoa` | paciente |
| `dia` (diário), `mes` (mensal, o 1º dia do mês) ou `ano` (anual) | o período |
| `custo` | soma do custo dos itens **com valor** no período (R$, corrigido pela inflação). Os sem valor contam 0 |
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
- **A inflação é uma aproximação:** não temos o reajuste que a Unimed pagou de fato. O IPCA geral leva o
  preço de tabela de 2015 ao mês de cada item; outro índice (ex.: o de saúde) daria outro crescimento.

---

## 6.1. Imputação do custo de medicamentos e materiais

Como a Unimed ainda não passou o valor de medicamentos e materiais, buscamos preços em fontes públicas
(`cost prices`, 1 preço por código) e multiplicamos pela quantidade da executante (`cost impute`).
O resultado entra no `custo` e no total do mês do paciente.

```bash
poetry install --with prices
poetry run python src/processing/main.py cost prices                  # fontes + preço de cada código
poetry run python src/processing/main.py cost prices --sources-only   # só baixa e organiza as fontes
```

```
custos/precos_publicos/
├── _downloads/                 planilhas baixadas (a TUSS é um zip de ~420 MB)
├── fontes/cmed.parquet         CMED/Anvisa, jun/2025: o teto de preço de cada apresentação (PF e PMC, ICMS 18%)
├── fontes/tuss20.parquet       TUSS 20 da ANS: código TUSS -> registro na Anvisa
├── fontes/bps.parquet          Banco de Preços em Saúde, 2023–2024: compras públicas, com a descrição do CATMAT
├── precos_por_codigo.parquet   o preço unitário de cada código de medicamento e material
└── manifesto.json              as fontes e a cobertura
```

Sem internet no servidor, rode o `--sources-only` numa máquina com internet e copie a pasta `fontes/`.

O código fica em [trajectories/domains/cost/build/drug_prices/](trajectories/domains/cost/build/drug_prices/):

| Arquivo | O que faz |
|---|---|
| `sources.py` | baixa a CMED, a TUSS 20 e o BPS e grava `fontes/` |
| `parsing.py` | lê as descrições: substância, dose, via, medida da unidade, tamanho da embalagem |
| `matching.py` | liga cada código a um preço (as regras abaixo) |
| `price_table.py` | o comando `cost prices`: lê os códigos da base e grava a tabela e o manifesto |

Cada código ganha o preço pela 1ª regra que funcionar:

| `fonte` | Como |
|---|---|
| `cmed_registro` | o código é da TUSS 20 e a descrição bate com o termo; o registro leva à apresentação da CMED |
| `cmed_nome` | a descrição genérica ("DIPIRONA 500MG/ML SOL INJ AMP 2ML") vira substância + dose + via; o preço é a mediana das apresentações da CMED iguais |
| `bps` | a descrição do CATMAT mais parecida (TF-IDF), com o mesmo item, os mesmos números e uma unidade que converte |

- O preço é o de **1 unidade como a Unimed descreve o item**: 1 ampola, 1 comprimido, ou a medida do
  "(CADA 1 MILILITRO)" e do "(CADA 2 UNIDADES)". O preço da embalagem da CMED é dividido pelo nº de
  unidades ou pelo volume.
- Da CMED usamos o **PF** (preço fábrica): ele existe para todos, e o PMC não existe para os de uso
  hospitalar. São **tetos**: o preço pago de fato costuma ser menor, sobretudo nos genéricos.
- `preco_tabela` é o preço levado ao mês-base da inflação (01/2015), na mesma escala do `custo_tabela`.
- Os códigos de material 905xxxxx são da Unimed e usam a mesma faixa de números da TUSS 20. Por isso o
  código só vale quando a descrição bate.
- O que fica sem preço tem `motivo_sem_preco`.

### Como o preço entra no custo (`cost impute`)

```bash
poetry run python src/processing/main.py cost process      # os procedimentos (como antes)
poetry run python src/processing/main.py cost prices       # a tabela de preços
poetry run python src/processing/main.py cost impute       # NOVO: quantidade da executante + custo imputado
poetry run python src/processing/main.py impact process    # o impacto lê o custo: refazer
```

O `cost impute` lê a executante mês a mês (retomável; `--redo-quantities` relê tudo), preenche as colunas
abaixo nos procedimentos e refaz o `custo`, o `custo_total` e o `n_sem_valor` dos pacientes e as séries.
Não lê o requisitante de novo. **Rodar `cost process` de novo apaga a imputação**: rode `cost prices` e
`cost impute` outra vez.

O requisitante não tem quantidade; a executante tem (`qtd_producao_item`). As duas views ligam pela
**solicitação + código do item** (`id_solic`, `cod_prod_med`). Na base inteira, com `id_solic > 0`, essa
ligação acha o par de 100% dos itens de medicamento e material, com o mesmo paciente e o mesmo nº de
linhas ([scripts/medir_ligacao_req_exe.py](../../scripts/medir_ligacao_req_exe.py)).

| Coluna | O que é |
|---|---|
| `custo_tabela` | o valor da view, sem mudança (vazio em medicamento e material) |
| `custo_impu_med_mat` | o custo imputado = preço público (`preco_tabela`) × `qtd_impu_med_mat` |
| `qtd_impu_med_mat` | a quantidade usada: a da executante, ou 1 (sem ligação ou cobrado em fração) |
| `qtd_veio_da_executante` | True: a quantidade é a da executante; False: o padrão, 1 |
| `custo` | (`custo_tabela` + `custo_impu_med_mat`) corrigido pelo IPCA do mês; entra no total do mês do paciente |

| Situação | `qtd_impu_med_mat` | `qtd_veio_da_executante` |
|---|---|---|
| o item liga com a executante | a soma da executante (estorno com o sinal), dividida entre as linhas do requisitante do mesmo item | True |
| linha do requisitante sem solicitação (~0,7%) | 1 | False |
| código **cobrado em fração** (abaixo) | 1 | False |
| código sem preço público | preenchida como acima (`custo_impu_med_mat` vazio) | True/False |
| **linha da executante sem solicitação (~0,8%)** | **fica fora** | — |

**Cobrado em fração.** O preço é o de 1 frasco, bisnaga ou frasco-ampola, mas a executante cobra alguns
produtos em mL, gota, UI, grama ou dose: a AMINOVEN de 500 mL vem com quantidade 500, e a insulina de
10 mL, com 6 a 22 UI por linha. Multiplicar daria 500 frascos. Nesses códigos, a quantidade da executante
é ignorada e o item **conta 1** (decisão: subestima, mas não explode). Com o preço por unidade, o código é
tratado como fracionado quando:
- é em **UI** (insulina, heparina...): sempre;
- tem **conteúdo** (≥ 5 mL ou ≥ 10 g) e a **quantidade mediana por linha** na executante é ≥ 5;
- tem **"(CADA ...)"** numa unidade que a leitura não converte ("(CADA 1 DOSE)", "(CADA 1 MILIGRAMA)") e a
  mediana é ≥ 5.

O soro de 100 mL (mediana 2 por linha) segue pela quantidade. Efeito colateral, sempre para menos: as
ampolas de 10 mL com mediana ≥ 5 e os produtos em UI de dose única também contam 1. A lista dos códigos
sai em `imputacao/manifesto.json` (`lista_codigos_fracionados`).

- Só medicamentos e materiais **com preço** e **sem valor na view** ganham `custo_impu_med_mat`. Os sem
  preço ficam vazios.
- Nos itens sem ligação, a conta é preço × 1, sem estimar quantidade. Nos itens cobrados por mL
  ("(CADA 1 MILILITRO)"), isso fica bem abaixo do real.
- **ATENÇÃO, ~1% fora:** as linhas **sem solicitação** (`id_solic <= 0`, ~0,7% do requisitante e ~0,8%
  da executante) não têm como ligar. As da executante **não entram** no custo, para não duplicar o
  consumo que talvez já esteja no requisitante. É pouco em %, mas é muito valor numa base deste tamanho.
  O `imputacao/manifesto.json` diz quantas linhas ficaram fora e quanto custariam
  (`fora_executante_sem_solicitacao`). Se um dia der para ligar essas linhas (paciente + código + data,
  por exemplo), é aqui que se recupera.
- Os itens da executante com solicitação que não estão no requisitante também ficam fora (medido:
  praticamente nenhum; o manifesto conta em `so_executante_com_solicitacao`).

```
custos/imputacao/
├── quantidades/bucket=BB/AAAA-MM.parquet   quantidade da executante por solicitação + código
├── por_codigo/AAAA-MM.parquet              por código: linhas e quantas com quantidade >= 5 (fracionados)
├── sem_solicitacao/AAAA-MM.parquet         as linhas da executante sem solicitação (fora do custo)
├── _meses/AAAA-MM.json                     marcador de mês lido (retomável)
└── manifesto.json                          cobertura, fracionados, o que ficou fora
```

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

O passo a passo para preparar a previsão está em [TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md](../../docs/TUTORIAL_CONSULTA_SERIES_TEMPORAIS_1.md).
