# Dados do processamento clínico

**Pasta no servidor sumatra:** `/data/predicao-clinica/trajetorias/`

O processamento clínico transforma a view `requisitante` da Unimed na **trajetória de eventos
clínicos** de cada paciente: consultas, exames e procedimentos médicos, com data. Ele também monta a
**tabela de pacientes**, que diz quem tem câncer de pulmão, próstata ou colorretal e desde quando.
**Não há nenhum valor em R$** no clínico. O custo fica num processamento separado
([DADOS_CUSTO.md](DADOS_CUSTO.md)).

- **Período:** atendimentos de 01/01/2015 em diante. Os dados vão até 06/2025.
- **Pacientes:** todos os beneficiários com algum evento, não só os com câncer. A coluna `grupo`
  separa os pacientes de interesse (seção 5).

```
trajetorias/
├── eventos/bucket=00.parquet ... bucket=15.parquet     1 linha por evento clínico
├── pacientes.parquet                                   1 linha por paciente
├── detalhes/
│   ├── pessoa/bucket=BB/          a view pessoa, separada por paciente
│   ├── drg/bucket=BB/             a view drg, separada por paciente
│   ├── comorbidades/bucket=BB/    a view comorbidades: só as comorbidades
│   └── programas/bucket=BB/       a view comorbidades: só os programas de cuidado
├── manifesto.json                 regras usadas, meses processados, totais, pacientes por grupo
└── qualidade.json                 quantas linhas cada etapa descartou ou colapsou
```

As pastas que começam com `_` (`_staging/`, `_cache/`) e o `_regras.json` são intermediários do
processamento e podem ser ignorados.

---

## 1. Buckets: como as tabelas grandes estão divididas

Os eventos (centenas de milhões de linhas) e os detalhes estão divididos em **16 partes**:

```
bucket = id_pessoa % 16          ->   bucket=00 ... bucket=15
```

- **Cada paciente está inteiro em um único bucket.** O paciente 12345 está sempre no `bucket=09`
  (12345 % 16 = 9), nos eventos, nos detalhes e também nos processamentos de custo e impacto.
- Cada arquivo é **ordenado por paciente e data**. Ler um paciente com `filters` lê só um pedaço do
  arquivo e é instantâneo.
- Para a base inteira, leia **um bucket por vez**. Somar ou agrupar por bucket dá o mesmo resultado
  que ler tudo junto, porque nenhum paciente fica dividido entre dois arquivos.
- `pacientes.parquet` é **um arquivo só**.

---

## 2. De onde vem: as views de origem

As views ficam em `/data/predicao-custo/views/`. As de utilização vêm em uma pasta por mês de
faturamento (`competencia_mes=AAAA-MM`).

| View | Para quê |
|---|---|
| `requisitante` | **os eventos** (um atendimento por linha, do ponto de vista de quem pediu) e o CID |
| `executante` | **só o CID** (ela tem CID em mais linhas que o requisitante) |
| `pessoa` | cadastro: sexo, nascimento, entrada e saída do plano |
| `drg` | internações classificadas por DRG |
| `comorbidades` | comorbidades e programas de cuidado |

A view de endereço não é usada.

**As colunas do `requisitante` que viram eventos:**

| Coluna da view | Vira |
|---|---|
| `id_pessoa_cliente` | `id_pessoa` |
| `dat_atendimento` | `data` |
| `id_solic` | `id_solic` |
| `cod_prod_med` | `cod_prod_med` |
| `dsc_prod_med` | `procedimento` (e a base de `rotulo` e `oncologico`) |
| `dsc_tipo_prod_med` | `tipo` |
| `nom_especialidade_prestador_req` | `especialidade` (e parte de `rotulo` e `oncologico`) |
| `dsc_tipo_atendimento` | `tipo_atendimento` |
| `id_pessoa_prestador_req` | `id_prestador` |
| `cod_tipo_registro` | `tipo_registro` |
| a pasta `competencia_mes=AAAA-MM` | `competencia_mes` |

As demais colunas da view (valor, quantidade, local de atendimento...) não entram nos eventos.

---

## 3. A limpeza dos eventos, passo a passo

Cada mês de faturamento da view passa pelas etapas abaixo, nesta ordem. O `qualidade.json` guarda
quantas linhas cada etapa descartou, com o nome do contador entre parênteses.

| # | Etapa | O que faz | Contador |
|---|---|---|---|
| 1 | Leitura | todas as linhas do mês | `linhas_lidas` |
| 2 | Linhas idênticas | linha repetida igual em todas as colunas lidas: fica uma | `dup_linhas_identicas` |
| 3 | Paciente inválido | `id_pessoa_cliente` vazio, não numérico ou ≤ 0 (-1 = paciente desconhecido): descartada | `descartado_paciente_invalido` |
| 4 | Data placeholder | `dat_atendimento` 1900-01-01 ou 9999-12-31: descartada | `descartado_data_sentinela` |
| 5 | Data inválida | data que não pode ser lida: descartada | `descartado_data_invalida` |
| 6 | Fora do período | atendimento antes de 01/01/2015 ou depois de 31/12/2025: descartada | `descartado_fora_periodo` |
| 7 | Placeholders de texto | "NAO INFORMADO", "NAO SE APLICA", "NAO IDENTIFICADO", "NI", "NA" e texto vazio viram **vazio**. Espaços nas pontas são removidos | — |
| 8 | Só itens clínicos | fica o item de tipo **CONSULTA, SERVICO COMPLEMENTAR ou HONORARIO**, ou qualquer item **oncológico** (seção 4.1). Material, medicamento, taxa e diária saem, a menos que sejam oncológicos | `descartado_item_nao_clinico` |
| 9 | Repetições no mês | linhas com a mesma chave (`id_pessoa`, `data`, `id_solic`, `cod_prod_med`) viram **um** evento. `n_linhas` guarda quantas eram | `dup_eventos_colapsados` |
| 10 | Repetições entre meses | o mesmo evento faturado em mais de um mês (refaturamento): fica o do **1º mês** | `dup_entre_competencias` |

- Os meses de faturamento lidos vão de 2015-01 até o fim do ano seguinte ao período, para pegar o
  faturamento atrasado.
- O total final de eventos está em `eventos_gerados`.
- A aba **Limpeza dos dados** do app clínico mostra esse funil em gráfico.

---

## 4. `eventos/`: 1 linha por evento

Um evento é um atendimento clínico de um paciente numa data. Cada bucket é ordenado por
`id_pessoa`, `data` e `rotulo`.

| Coluna | Origem | Direto ou calculado | Limpeza e observações |
|---|---|---|---|
| `id_pessoa` | `requisitante.id_pessoa_cliente` | direto | convertido para inteiro; inválidos descartados (etapa 3) |
| `data` | `requisitante.dat_atendimento` | direto | só o dia, sem a hora; datas inválidas e fora do período descartadas (etapas 4–6) |
| `id_solic` | `requisitante.id_solic` | direto | número da guia/solicitação; -1 ou ≤ 0 vira vazio |
| `cod_prod_med` | `requisitante.cod_prod_med` | direto | código do procedimento (texto); placeholders viram vazio |
| `procedimento` | `requisitante.dsc_prod_med` | direto | descrição como veio da view, sem espaços nas pontas |
| `tipo` | `requisitante.dsc_tipo_prod_med` | direto | CONSULTA, SERVICO COMPLEMENTAR, HONORARIO (ou outro tipo, se oncológico) |
| `especialidade` | `requisitante.nom_especialidade_prestador_req` | direto | especialidade de **quem pediu** o atendimento |
| `tipo_atendimento` | `requisitante.dsc_tipo_atendimento` | direto | ambulatorial, hospitalar ou pronto atendimento |
| `rotulo` | `procedimento`, `tipo` e `especialidade` | **calculado** | a categoria do evento pelas regras da seção 4.1 (tomografia, hemograma, quimioterapia, `consulta: oncologia`...) |
| `categoria` | `rotulo` | **calculado** | o rótulo juntado em 10 grupos (os grupos de grupos da tarefa 2). A tabela das categorias e o comando que refaz só esta coluna estão em [DADOS_CUSTO.md](DADOS_CUSTO.md#a-coluna-categoria) |
| `oncologico` | `procedimento` e `especialidade` | **calculado** | verdadeiro se o procedimento ou a especialidade é oncológica (seção 4.1) |
| `id_prestador` | `requisitante.id_pessoa_prestador_req` | direto | o profissional que pediu; convertido para inteiro (-1 = sem prestador, mantido) |
| `tipo_registro` | `requisitante.cod_tipo_registro` | direto | código do tipo de registro |
| `n_linhas` | contagem | **calculado** | quantas linhas da view, no mesmo mês de faturamento, viraram este evento (etapa 9) |
| `competencia_mes` | a pasta do mês na view | direto | mês de faturamento (`AAAA-MM`) em que o evento apareceu primeiro (etapa 10) |

### 4.1 Como `rotulo` e `oncologico` são definidos

As regras ficam em `trajectories/config/rules.py`. São expressões regulares aplicadas sobre a
descrição em **maiúsculas e sem acento**. Elas estão gravadas no `manifesto.json` (`config`).

**`rotulo`:**
1. A **primeira** regra que casa com a descrição do procedimento dá o rótulo. A ordem importa: as
   regras oncológicas vêm antes das genéricas. Os rótulos são:
   - oncologia: quimioterapia, radioterapia, anatomopatologico, medicina nuclear, biopsia, psa,
     marcador tumoral;
   - exames por imagem e endoscópicos: colonoscopia, broncoscopia, endoscopia, mamografia, tomografia,
     ressonancia, ultrassom, ecocardiograma, exame cardiaco, raio-x, funcao pulmonar;
   - laboratório: hemograma, glicemia, perfil lipidico, funcao renal, funcao hepatica, tireoide,
     eletrolitos, inflamacao, hemoterapia, coagulacao, cultura, urina, vitaminas e ferro;
   - atendimento: consulta, internacao, urgencia;
   - terapias: fisioterapia, psicologia.
2. **Consulta** (pela regra ou pelo `tipo` CONSULTA) vira `consulta: <especialidade>`, por exemplo
   `consulta: oncologia clinica`. Se a especialidade é genérica ou vazia, fica só `consulta`.
3. Sem regra: o **honorário** vira `cirurgia e procedimentos` (prostatectomia, colectomia...). O
   resto vira `outros: <tipo>`.

**`oncologico`:** verdadeiro se acontece pelo menos uma destas condições:
- a descrição tem QUIMIOTERAP, ANTINEOPLAS, QT ORAL, TERAPIA ONCOLOGICA, RADIOTERAP, BRAQUITERAP,
  ACELERADOR LINEAR, BIOPSIA, ANATOMOPATOLOG ou IMUNOHISTOQUIM. Ficam de fora o antibiograma, a
  endoscopia "com ou sem biópsia" e o teste de urease/H. pylori;
- a especialidade de quem pediu tem ONCOLOG, CANCEROLOG ou RADIOTERAP.

O 1º evento oncológico do paciente é um dos candidatos à data do diagnóstico (a sentinela, seção 5).

---

## 5. `pacientes.parquet`: 1 linha por paciente

**Quem entra:** todo paciente com **pelo menos um evento** e também quem tem DRG ou CID de um dos 3
cânceres, mesmo sem evento. Cada paciente aparece uma vez só. A tabela junta 6 blocos por
`id_pessoa`:

### a) Resumo dos eventos (calculado de `eventos/`)

| Coluna | Como é calculada |
|---|---|
| `n_eventos` | nº de eventos do paciente (0 se só entrou pelo DRG/CID) |
| `n_dias_com_evento` | nº de datas diferentes com algum evento |
| `primeiro_evento`, `ultimo_evento` | a data do 1º e do último evento |
| `primeiro_onco_data`, `primeiro_onco_evento` | data e `rotulo` do 1º evento oncológico |

### b) Cadastro (view `pessoa`)

| Coluna | Origem | Limpeza |
|---|---|---|
| `sexo` | `cod_tipo_sexo` | direto |
| `data_nascimento` | `dat_nascimento` | convertida para data |
| `titularidade` | `dsc_titularidade` | a view repete a pessoa como TITULAR e como DEPENDENTE; em vez de escolher uma, a coluna lista todas (`"DEPENDENTE \| TITULAR"`) |
| `data_inclusao`, `data_exclusao` | `dat_inclusao_cliente`, `dat_exclusao_cliente` | entrada e saída do plano. Quando a pessoa tem várias linhas, fica a de **inclusão mais recente** |
| `produto`, `cliente_assistencial` | `cod_tipo_produto`, `ind_cliente_assistencial` | direto |

Colunas 100% vazias ou com um valor só são **removidas** e listadas em `qualidade.json`
(`colunas_removidas`). Por isso `data_exclusao`, `produto` ou `cliente_assistencial` podem não estar
na tabela.

### c) Internações com DRG (view `drg`, calculado por paciente)

| Coluna | Como é calculada |
|---|---|
| `n_internacoes_drg` | nº de linhas da view `drg` do paciente (1 por internação classificada) |
| `dias_internacao_total` | soma de `qtd_dias_permanencia_real` (-1 e negativos viram vazio) |
| `drg_mais_frequente` | o `dsc_drg_brasil` que mais aparece |
| `drg_pulmao`, `drg_prostata`, `drg_colorretal` | alguma descrição DRG (`dsc_drg_brasil` ou `dsc_drg_refinado`) casa com o câncer: "NEOPLASIA" + sistema respiratório / reprodutivo masculino / digestivo. Descrições com "EXCETO", "NAO NEOPLAS" etc. não contam |

O DRG agrupa por sistema do corpo, então é uma **aproximação**: "neoplasia do sistema digestivo"
não é só colorretal. Ele só existe para quem foi internado.

### d) CID de câncer (coluna `id_diag_cid` das views `requisitante` e `executante`, todos os meses)

| Coluna | Como é calculada |
|---|---|
| `cid_pulmao_data`, `cid_prostata_data`, `cid_colorretal_data` | a data do **1º** atendimento com CID desse câncer |
| `cid_codigo` | o código do 1º CID de câncer dos 3 (sem ponto: C34.9 vira `C349`) |
| `cid_outro_cancer` | tem CID de outra neoplasia (capítulo C ou D00–D48, metástase inclusive) |

| Câncer | CIDs |
|---|---|
| pulmão | C34; D02.2 (in situ); D38.1 (comportamento incerto) |
| próstata | C61; D07.5; D40.0 |
| colorretal | C18–C21; D01.0–D01.3; D37.3–D37.5 |

- O CID é normalizado: maiúsculas, sem ponto e sem espaço. Vazio, "NI" e -1 são ignorados.
- Vale o mesmo filtro de paciente válido e período dos eventos.
- A coluna `cod_cid` das views vem vazia, por isso o processamento usa `id_diag_cid`.

### e) Comorbidades (view `comorbidades`)

| Coluna | Como é calculada |
|---|---|
| `n_comorbidades` | nº de comorbidades **diferentes** do paciente (0 se nenhuma) |
| `comorbidades` | as comorbidades em texto, separadas por `; ` |

Só contam as linhas que têm comorbidade (`dsc_comorbidade`). As linhas de programa de cuidado não
contam (veja `detalhes/programas`).

### f) Câncer, sentinela e grupo (calculados dos blocos acima)

| Coluna | Como é calculada |
|---|---|
| `cancer_pulmao`, `cancer_prostata`, `cancer_colorretal` | `drg_<câncer>` **ou** `cid_<câncer>_data` preenchida. O paciente pode ter mais de um |
| `cancer_drg`, `cancer_cid` | algum dos 3 veio do DRG / do CID |
| `fonte_cancer` | `drg`, `cid` ou `drg+cid` (quem tem os dois conta uma vez) |
| `tipo_cancer` | os cânceres em texto: `"pulmao"`, `"pulmao\|colorretal"`... |
| `sentinela_data` | **a data tratada como o diagnóstico**: a mais cedo entre o 1º CID de câncer e o 1º evento oncológico. No empate, vale o evento oncológico. Só existe para quem tem um dos 3 cânceres |
| `sentinela_origem` | `CID` ou `evento oncológico` |
| `sentinela_evento` | o `rotulo` do evento sentinela, ou "CID de câncer" |
| `idade_no_sentinela` | anos completos entre `data_nascimento` e `sentinela_data` |
| `grupo` | a classificação do paciente (abaixo) |

| `grupo` | Quem é |
|---|---|
| `cancer_com_sentinela` | DRG ou CID de um dos 3 cânceres, **com** data de sentinela: o público principal |
| `cancer_sem_sentinela` | DRG de câncer, mas sem CID nem evento oncológico, então sem data de diagnóstico |
| `onco_sem_diagnostico` | tem evento oncológico, mas nem DRG nem CID de um dos 3 (outro câncer, ou diagnóstico não registrado) |
| `sem_sinal_cancer` | nenhum sinal de câncer de pulmão, próstata ou colorretal |

O `manifesto.json` traz quantos pacientes há em cada grupo (`grupos`).

---

## 6. `detalhes/`: as views de cadastro, separadas por paciente

As views `pessoa`, `drg` e `comorbidades` estão gravadas **com todas as colunas originais**,
separadas pelos mesmos 16 buckets. Leia a pasta `bucket=BB/`, que pode ter mais de um arquivo.
Servem para consultar a ficha completa de um paciente.

| Tabela | Colunas | Limpeza |
|---|---|---|
| `pessoa` | `seq_individuo`, `id_pessoa`, `dat_inclusao_cliente`, `dat_exclusao_cliente`, `ind_cliente_assistencial`, `cod_tipo_produto`, `idade`, `dat_nascimento`, `cod_tipo_sexo`, `dsc_titularidade` | como veio da view. Placeholders viram vazio e linhas sem `id_pessoa` válido saem. As repetições (titular/dependente, várias inclusões) **ficam** |
| `drg` | `id_procedimento_drg`, `id_pessoa`, `dsc_drg_brasil`, `dsc_drg_refinado`, `qtd_dias_permanencia_real` | a mesma: 1 linha por internação com DRG |
| `comorbidades` | `id_pessoa`, `data` (`dat_evento`), `comorbidade` (`dsc_comorbidade`), `classificacao` (`dsc_classificacao`: OURO/PRATA/BRONZE) | só as linhas com comorbidade (origem RCS), sem repetições |
| `programas` | `id_pessoa`, `programa` (`codigo`), `data`, `cid`, `lesao_orgao_alvo`, `categoria_lesao`, `data_lesao`, `atencao_domiciliar`, `outros` | as linhas de programa de cuidado (origem CUIDADO): o JSON `atributos` aberto em colunas. O número de processo judicial **não** é gravado |

A view `comorbidades` mistura duas coisas, comorbidades e programas de cuidado. Por isso ela vira
duas tabelas. A `data_atualizacao` da view é só a data de carga e não é usada.

---

## 7. `qualidade.json` e `manifesto.json`

- **`qualidade.json`:**
  - `contagens`: os contadores da seção 3, mais os do cadastro (`pessoa_linhas_colapsadas`,
    `pessoa_titularidade_ambigua`, `pacientes_sem_pessoa`, `pacientes_sem_drg`...), do CID
    (`cid_linhas_cancer`, `cid_pacientes_cancer`) e dos grupos (`grupo_<nome>`);
  - `colunas_removidas`: as colunas vazias ou constantes que saíram, e por quê.
- **`manifesto.json`:**
  - `config`: todas as regras usadas (regex, tipos de item, período, nº de buckets);
  - `competencias`: os meses de faturamento processados;
  - `n_pacientes`, `n_eventos`, `grupos` e `gerado_em`.

---

## 8. Limitações conhecidas

- O CID existe em cerca de 19% das linhas do requisitante e 41% do executante, quase nunca no
  ambulatório. Por isso o câncer usa também o DRG, e a sentinela usa também o 1º evento oncológico.
- O DRG só existe para quem foi internado e é uma aproximação por sistema do corpo.
- `id_prestador` = -1 quer dizer sem prestador.
- As datas são as do atendimento cobrado, não as de alta.

---

## 9. Como ler (Python + pandas)

```python
import pandas as pd

CLINICO = "/data/predicao-clinica/trajetorias"

# pacientes com câncer e data de diagnóstico
pac = pd.read_parquet(f"{CLINICO}/pacientes.parquet",
                      columns=["id_pessoa", "grupo", "tipo_cancer", "sentinela_data"],
                      filters=[("grupo", "==", "cancer_com_sentinela")])

# a trajetória de 1 paciente: só o bucket dele
pid = 12345
ev = pd.read_parquet(f"{CLINICO}/eventos/bucket={pid % 16:02d}.parquet",
                     filters=[("id_pessoa", "==", pid)])

# a base inteira, um bucket por vez (ex.: eventos oncológicos por rótulo)
partes = []
for b in range(16):
    e = pd.read_parquet(f"{CLINICO}/eventos/bucket={b:02d}.parquet",
                        columns=["id_pessoa", "rotulo"], filters=[("oncologico", "==", True)])
    partes.append(e.groupby("rotulo").size())
por_rotulo = pd.concat(partes).groupby(level=0).sum().sort_values(ascending=False)

# a ficha de 1 paciente (pasta do bucket)
drg = pd.read_parquet(f"{CLINICO}/detalhes/drg/bucket={pid % 16:02d}", filters=[("id_pessoa", "==", pid)])
```

**Duas regras:** use `columns=` para ler só as colunas necessárias e `filters=` para ler só os
pacientes ou períodos de interesse.

O app clínico (`python main.py clinical app`) mostra a descrição de cada coluna ao passar o mouse no
cabeçalho das tabelas.
