# Dados do processamento de impacto dos prestadores (PP2)

**Pasta no servidor sumatra:** `/data/predicao-custo/impactos/`

**PP2:** *Qual é o impacto da variabilidade entre prestadores (profissionais e instituições) no custo
de internação e no manejo anual desses pacientes?*

O processamento de impacto parte dos `procedimentos/` do custo ([DADOS_CUSTO.md](DADOS_CUSTO.md)) e
da view `recebedor`. Ele identifica as **internações** de cada paciente e compara o **custo médio por
paciente** entre os prestadores de um mesmo procedimento. Grava **só agregados**: nenhuma linha de
item.

- **Pacientes:** as internações e `pacientes.parquet` cobrem todos os pacientes. A comparação entre
  prestadores usa **só os pacientes com câncer de pulmão, próstata ou colorretal** (os mesmos do
  clínico e do custo).
- **Itens usados na comparação:** só os itens **com valor** (custo diferente de zero) e **com
  prestador** (`id_prestador` > 0).
- **Período:** 01/2015 a 06/2025, então 2025 é parcial (o `manifesto.json` guarda o último mês em
  `periodo`).

```
impactos/
├── pacientes.parquet                       todos os pacientes: câncer, internado, 1ª internação
├── internacoes/bucket=00.parquet ... bucket=15.parquet   1 linha por internação
├── prestador_procedimento/
│   ├── requisitante/                       o PROFISSIONAL (quem pediu)
│   │   ├── mensal/ano=2015.parquet ... ano=2025.parquet
│   │   ├── anual/ano=2015.parquet  ... ano=2025.parquet
│   │   └── janela_internacao.parquet
│   └── recebedor/                          a INSTITUIÇÃO (quem recebeu o pagamento)
│       └── (mesma estrutura)
├── variabilidade/
│   ├── requisitante/mensal.parquet, anual.parquet, janela_internacao.parquet
│   └── recebedor/(os mesmos)
├── sankey/requisitante.parquet, recebedor.parquet
├── prestadores.parquet                     dimensão: tipo e especialidade de cada prestador
├── procedimentos.parquet                   dimensão: descrição e rótulo de cada procedimento
├── manifesto.json, qualidade.json
└── _linhas/                                intermediário: a view recebedor lida mês a mês (ignore)
```

Só `internacoes/` é dividida em buckets (`bucket = id_pessoa % 16`, o mesmo do clínico e do custo).
O resto é dividido por visão, período e ano.

---

## 1. As chaves que se repetem

### `visao`: quem é o prestador

| Visão | Quem é | De onde vem o custo |
|---|---|---|
| `requisitante` | o **profissional** que pediu o atendimento | os `procedimentos/` do custo: `custo` = `vlr_unid_proced` da linha × o fator da inflação do mês |
| `recebedor` | a **instituição** que recebeu o pagamento (hospital, laboratório, clínica...) | a view `recebedor`, com a mesma limpeza do custo: `custo` = `vlr_unid_proced` × `qtd_producao_item` × o fator da inflação do mês, **com o sinal** (estorno = quantidade negativa, somado com o sinal) |

As duas visões **não somam o mesmo total**. O recebedor não traz o honorário pago direto ao médico
cooperado e cobre cerca de 26% do custo do requisitante. Compare prestadores **dentro** de uma visão.

Nas duas visões o custo é o **corrigido pela inflação** (IPCA geral, fator 1 em 01/2015; ver
[DADOS_CUSTO.md](DADOS_CUSTO.md), *A inflação*). O do requisitante já vem corrigido dos procedimentos. O
do recebedor fica de tabela em `_linhas/` e é corrigido na leitura, com o `inflacao.parquet` do custo.
Depois de um `cost inflation`, rode o `impact process` de novo: `_linhas/` é mantida.

### `cancer`

`pulmao`, `prostata`, `colorretal` ou `3 cânceres` (quem tem pelo menos um dos três, contado uma vez).
Quem tem dois cânceres entra nos dois.

### `recorte`: internado e não internado

Dois filtros em cascata. Primeiro o paciente, depois, só para o internado, o item:

| `recorte` | O que entra |
|---|---|
| `geral` | todos os pacientes, todos os itens |
| `paciente_nao_internado` | pacientes que **nunca** tiveram internação nos dados |
| `paciente_internado` | pacientes que tiveram **alguma** internação nos dados, com todos os itens |
| `internado_na_internacao` | do internado, só os itens com data **dentro** de uma internação dele |
| `internado_fora_internacao` | do internado, só os itens **fora** das internações (o ambulatório) |

### Período

| Período | Coluna | Arquivos |
|---|---|---|
| mensal | `mes` (1º dia do mês) | um arquivo por ano |
| anual | `ano` | um arquivo por ano |
| janela da internação | `janela_meses` (= 12) | um arquivo só |

A **janela da internação** são os 12 meses a partir do início da **1ª internação** do paciente (a
"sentinela de internação"). Só entram os pacientes internados com os 12 meses inteiros dentro dos
dados, e todos são internados. Por isso nela só existem os recortes `geral`,
`internado_na_internacao` e `internado_fora_internacao`.

---

## 2. Como a internação é identificada

1. Pega os itens do requisitante (todos, com e sem valor) com local de atendimento
   `INTERNACAO EM HOSPITAL` (`requisitante.dsc_tipo_local_atend`).
2. Junta por paciente e dia.
3. Dias seguidos do mesmo paciente, com até **1 dia sem item** entre eles, formam **uma**
   internação. As datas são de cobrança, não de alta: um dia sem item não quer dizer alta.
4. A internação **nunca** é definida pelo `id_solic`: uma guia ambulatorial pode conter uma UTI e
   viraria uma internação longa.

Hospital-dia e internação domiciliar não contam. A internação usada nas duas visões é sempre a do
requisitante.

---

## 3. `internacoes/`: 1 linha por internação

| Coluna | Como é calculada |
|---|---|
| `id_pessoa` | paciente |
| `n_internacao` | ordem da internação do paciente (1 = a 1ª) |
| `inicio`, `fim` | a 1ª e a última data com item da internação |
| `dias` | `fim - inicio + 1` |
| `dias_com_item` | dias com pelo menos um item |
| `n_diarias` | itens do tipo DIARIA |
| `n_itens` | itens da internação |
| `custo` | soma do custo dos itens com valor (R$). Diárias, materiais e medicamentos não têm valor, então é só honorário e serviço |

---

## 4. `prestador_procedimento/`: o custo de cada prestador em cada procedimento

1 linha por `visao` × `cancer` × `recorte` × `id_prestador` × `cod_prod_med` × período.

Como é calculado:
1. Para cada prestador, procedimento, período e paciente, soma o custo dos itens: é o **custo do
   paciente** com aquele prestador naquele procedimento.
2. Junta os pacientes do prestador:

| Coluna | Como é calculada |
|---|---|
| `custo_total` | soma do custo de todos os pacientes (R$) |
| `n_itens` | itens cobrados |
| `n_pacientes` | pacientes diferentes |
| `custo_medio_paciente` | `custo_total ÷ n_pacientes`: **a medida comparada entre prestadores** |
| `desvio_padrao_paciente` | desvio padrão amostral do custo por paciente, dentro do prestador (vazio com 1 paciente) |
| `custo_medio_item` | `custo_total ÷ n_itens`: o **preço** médio por item |
| `itens_por_paciente` | `n_itens ÷ n_pacientes`: a **quantidade** por paciente |

`custo_medio_paciente = custo_medio_item × itens_por_paciente`. Assim dá para ver se um prestador é
mais caro pelo **preço** ou pela **quantidade**. Na consulta do profissional, por exemplo, o preço é
tabelado (R$ 113,04 na tabela) e toda a diferença entre médicos vem da quantidade. Com a inflação, o
preço por item é o mesmo para todos no **mês**; no **ano** e na **janela** muda um pouco com o mês em que
cada prestador fez os itens.

---

## 5. `variabilidade/`: o mesmo procedimento comparado entre prestadores

1 linha por `visao` × `cancer` × `recorte` × `cod_prod_med` × período. A base é a lista de
`custo_medio_paciente` dos prestadores do procedimento. **Cada prestador pesa igual.**

| Coluna | O que é |
|---|---|
| `n_prestadores` | prestadores do procedimento no período |
| `n_pacientes`, `custo_total` | pacientes e custo do procedimento, todos os prestadores juntos (o paciente conta uma vez) |
| `custo_medio_paciente` | `custo_total ÷ n_pacientes` (ponderado pelos pacientes) |
| `media_entre_prestadores`, `mediana_entre_prestadores` | média e mediana dos custos médios dos prestadores |
| `desvio_entre_prestadores` | desvio padrão (amostral) dos custos médios dos prestadores |
| `cv_entre_prestadores` | coeficiente de variação = desvio ÷ média. 0 = todos iguais; 0,5 = variam cerca de 50% em torno da média |
| `p10`, `p90` | percentis 10 e 90 dos custos médios dos prestadores |
| `razao_p90_p10` | `p90 ÷ p10`: quantas vezes os prestadores caros custam mais que os baratos, sem depender dos extremos (vazio se p10 ≤ 0) |

Com poucos prestadores (2 ou 3), CV e p90/p10 são instáveis. O app filtra por um mínimo de
prestadores, e na consulta direta convém fazer o mesmo.

---

## 6. As outras tabelas

| Arquivo | Uma linha por | Colunas |
|---|---|---|
| `pacientes.parquet` | paciente (todos os do custo) | `id_pessoa`, `grupo`, `tipo_cancer`, `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal`, `sentinela_data` (iguais às do custo); `paciente_internado`, `primeira_internacao` (início da 1ª), `n_internacoes`, `dias_internado` (soma dos `dias`); `janela_internacao_completa` (tem os 12 meses depois da 1ª internação nos dados); `custo_janela_internacao` (custo do requisitante nesses 12 meses, vazio se a janela não está completa) |
| `sankey/<visao>.parquet` | paciente × período × prestador | `id_pessoa`, `janela`, `id_prestador`, `custo`, `n_itens`. Os períodos contam a partir do início da 1ª internação: `-6 a -3m`, `-3 a 0m`, `1ª internação` (do início ao fim dela), `até 3m depois`, `3 a 6m depois`, `6 a 12m depois` (estes três só depois do fim da 1ª internação). Só pacientes com câncer e janela completa |
| `prestadores.parquet` | visão × prestador | `visao`, `id_prestador`, `tipo_prestador` e `especialidade` (os mais frequentes nos itens do prestador, de todos os pacientes); `n_pacientes`, `n_procedimentos`, `n_itens`, `custo_total` (só pacientes com câncer) |
| `procedimentos.parquet` | código de procedimento | `cod_prod_med`, `procedimento`, `rotulo`, `categoria`, `tipo` (os mais frequentes do código; a `categoria` é a do rótulo, ver [DADOS_CUSTO.md](DADOS_CUSTO.md#a-coluna-categoria)); `n_descricoes` (quantas descrições diferentes o código teve; > 1 = o código foi usado para coisas diferentes). Aqui `consulta: <especialidade>` vira só `consulta` |

---

## 7. `qualidade.json` e `manifesto.json`

- **`qualidade.json`:** quantos itens ficaram sem valor ou sem prestador em cada visão
  (`requisitante_itens_sem_prestador`, `requisitante_custo_sem_prestador_reais`...), os estornos
  (`recebedor_itens_estorno`, `recebedor_custo_estorno_reais`), os contadores da leitura do
  recebedor (os mesmos nomes da limpeza do clínico, com o prefixo `recebedor_`) e os totais de
  pacientes, internados e internações.
- **`manifesto.json`:**
  - `config`: regras (locais de internação, folga de dias, meses da janela, recortes, visões);
  - `custos`: qual processamento de custo foi usado, com a inflação dele (`inflacao`: índice e mês-base);
  - `anos` e `periodo` (o 1º e o último mês com dado de cada visão);
  - `janela_internacao`: o fim dos dados e a última 1ª internação que ainda tem janela completa.

---

## 8. Limitações conhecidas

- O "custo de internação" é só **honorário e serviço**: diária, material, medicamento e taxa não têm
  valor nas views.
- No requisitante, parte do custo não tem prestador (`id_prestador` = -1, por exemplo o
  `tipo_registro` "I") e fica fora da comparação. O `qualidade.json` diz quanto.
- `paciente_internado` olha o paciente em todo o período dos dados, não só no ano analisado.

---

## 9. Como ler (Python + pandas)

```python
import pandas as pd

IMPACTOS = "/data/predicao-custo/impactos"

# variabilidade entre profissionais em 2024, 3 cânceres, todos os pacientes
var = pd.read_parquet(f"{IMPACTOS}/variabilidade/requisitante/anual.parquet",
                      filters=[("ano", "==", 2024), ("cancer", "==", "3 cânceres"),
                               ("recorte", "==", "geral")])
var = var[var["n_prestadores"] >= 3]

# os prestadores de um procedimento (consulta em consultório), do mais caro ao mais barato
pp = pd.read_parquet(f"{IMPACTOS}/prestador_procedimento/requisitante/anual/ano=2024.parquet",
                     filters=[("cod_prod_med", "==", "10101012"), ("cancer", "==", "3 cânceres"),
                              ("recorte", "==", "geral")])
prest = pd.read_parquet(f"{IMPACTOS}/prestadores.parquet", filters=[("visao", "==", "requisitante")])
pp = pp.merge(prest[["id_prestador", "tipo_prestador", "especialidade"]], on="id_prestador", how="left")
pp = pp.sort_values("custo_medio_paciente", ascending=False)

# nomes dos procedimentos
nomes = pd.read_parquet(f"{IMPACTOS}/procedimentos.parquet")
```

O app de custo (`python main.py cost app`, seção **PP2 · Impacto dos prestadores**) mostra essas
tabelas com gráficos e explica cada coluna no cabeçalho.
