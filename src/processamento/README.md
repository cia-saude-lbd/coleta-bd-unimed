# Processamento — trajetórias de pacientes

Constrói a **trajetória de cada paciente** (eventos de 2015 a 2025 a partir da view
`requisitante`), identifica o **evento sentinela** de câncer e salva tudo em Parquet.
A consulta (app Streamlit) lê o que foi salvo, sem recalcular. Tudo roda por `main.py`.

## Instalação (Poetry)

Dependências ficam no `pyproject.toml` da raiz do repositório.

```bash
poetry install                      # processamento + testes
poetry install --with coleta        # + boto3/dotenv (src/coleta)
poetry install --with analise       # + matplotlib/ipykernel (src/analise)
```

## Uso

```bash
poetry run python src/processamento/main.py processar                      # detecta a pasta das views
poetry run python src/processamento/main.py processar --base /data/predicao-custo/views
poetry run python src/processamento/main.py qualidade                      # o que foi descartado e por quê
poetry run python src/processamento/main.py app                            # consulta (Streamlit)
poetry run pytest                                                           # testes
```

`poetry run trajetorias <comando>` é um atalho equivalente. O terminal só **gera** (`processar`) e
**confere** (`qualidade`); toda consulta — paciente, ficha completa, coortes, Sankey — é no app.
`processar` é retomável (mês já feito é pulado); `--forcar` reprocessa tudo — obrigatório depois
de mudar `regras.py`.

## Consultar os dados

Passo a passo em Python (pacientes, eventos, grupos, base inteira): [TUTORIAL_CONSULTA.md](TUTORIAL_CONSULTA.md)
ou, pronto para rodar, o notebook [`src/analise/04_consulta_trajetorias.ipynb`](../analise/04_consulta_trajetorias.ipynb).

## Rodando no servidor (sumatra)

As pastas vêm do `.env` da raiz do repositório (o mesmo da coleta; modelo em `.env.example`):

```bash
DATA_DIR="/data/predicao-custo/views"                     # onde estão as views baixadas
TRAJETORIAS_PASTA="/data/predicao-clinica/trajetorias"    # onde o processamento grava
```

```bash
cd ~/coleta-bd-unimed && git pull
python3 --version                                    # precisa ser >= 3.11
poetry install

# longo: rode em tmux/nohup; se cair, rode de novo que ele retoma do último mês
nohup poetry run python src/processamento/main.py processar > processar.log 2>&1 &
tail -f processar.log

poetry run python src/processamento/main.py qualidade
```

Todos os comandos (`processar`, `qualidade`, `app`) usam essas pastas sem `--base`/`--pasta`.
Uma variável exportada no terminal tem prioridade sobre o `.env`.

## Arquitetura

O sistema faz duas coisas: **constrói** as trajetórias (uma vez, pesado) e **consulta**
o que foi construído (rápido, sem recalcular). A estrutura segue essa divisão, com o pipeline na raiz:

```
src/processamento/
├── main.py                    entrada única (chama interface/cli.py)
├── trajetorias/
│   ├── pipeline.py            PipelineTrajetorias: 4 etapas (eventos → consolidação → pacientes → detalhes)
│   ├── config/
│   │   ├── regras.py          regras EDITÁVEIS: rótulos, padrões oncológicos, DRG de câncer
│   │   ├── config.py          Config: caminhos, período, nº de buckets, assinatura das regras
│   │   └── armazenamento.py   o que é gravado e onde (colunas + caminhos)
│   ├── construcao/            peças usadas pelo pipeline
│   │   ├── fonte.py           leitura das views baixadas (mês, view inteira, fatias)
│   │   ├── qualidade.py       sentinelas -> nulo, colunas sem informação, RelatorioQualidade
│   │   ├── eventos.py         rótulos, eventos de um mês, deduplicação, resumo por paciente
│   │   ├── comorbidades.py    ConstrutorComorbidades: view -> tabelas comorbidades e programas
│   │   └── pacientes.py       dimensões (pessoa, endereco, drg, comorbidades), sentinela, montagem
│   ├── consulta/              LÊ o que o pipeline gravou
│   │   ├── repositorio.py     Trajetoria (1 paciente) + RepositorioTrajetorias
│   │   ├── sankey.py          AnaliseSankey: janelas antes do sentinela, filtros, figura
│   │   └── limpeza.py         ResumoLimpeza: funil de descartes, dimensões, grupos
│   └── interface/
│       ├── cli.py             main.py: processar, qualidade, app
│       ├── app.py             Streamlit: Introdução, Sankey, Paciente, Limpeza dos dados
│       ├── introducao.py      textos da aba Introdução e da nota dos grupos
│       └── dicionario.py      o que é cada coluna (dica no cabeçalho das tabelas)
└── tests/
    ├── conftest.py            base sintética com um caso de cada
    ├── test_construcao.py     peças isoladas + pipeline completo
    ├── test_consulta.py       repositório, série temporal e Sankey
    └── test_app.py            app Streamlit
```

Dependências: `interface` → `pipeline` → `construcao` → `config`; `consulta` → `config`.
`consulta` não importa nada da construção — só o contrato em `config/armazenamento.py`.

Uso como biblioteca:

```python
from trajetorias.consulta.repositorio import RepositorioTrajetorias
from trajetorias.consulta.sankey import AnaliseSankey
repo = RepositorioTrajetorias()
repo.trajetoria(123456)                         # eventos em ordem + metadados
a = AnaliseSankey(repo.eventos_de(repo.coorte("cancer", "pulmao")), repo.pacientes())
a.ranking([("-3 a 0m", "tomografia")])
```

## O que é salvo (`data/processamento/trajetorias/`)

| Arquivo | Conteúdo |
|---|---|
| `eventos/bucket=BB.parquet` | 1 linha por evento (formato longo, ordenado por paciente e data): 15 colunas padronizadas (`id_pessoa, data, rotulo, procedimento, tipo, especialidade, oncologico, valor_unitario, n_linhas, competencia_mes…`) |
| `detalhes/<tabela>/bucket=BB/` | por paciente: `pessoa`, `endereco`, `drg` (linhas originais das views), `comorbidades` (data, comorbidade, classificação) e `programas` (programas de cuidado, com o JSON `atributos` aberto), separadas da view comorbidades. Consulta: `repo.detalhe(tabela, id)` |
| `pacientes.parquet` | 1 linha por paciente: resumo dos eventos, sexo/nascimento, cidade, DRG (`cancer_<tipo>`, internações, dias), comorbidades, `sentinela_data`, `sentinela_evento`, `tipo_cancer`, `grupo`, `idade_no_sentinela` |
| `qualidade.json` | tudo o que foi descartado/colapsado e colunas removidas |
| `manifesto.json` | regras usadas (assinatura), competências, totais, grupos |
| `_cache/` | pré-cálculos do app (base do Sankey), criados na 1ª abertura após cada processamento; pode apagar |

Rodando sobre a **amostra**, a saída vai para `data/processamento/amostra/` e nunca
sobrescreve o processamento real.

## Regras e decisões

- **Evento** = item clínico (consulta, serviço complementar, honorário) numa data;
  itens de cobrança (material, medicamento, taxa, diária) ficam fora, **exceto se forem
  oncológicos** (ex.: quimioterápico). Chave: `(id_pessoa, data, id_solic, cod_prod_med)`.
- **Duplicatas** (contadas em `qualidade.json`): linhas idênticas nas colunas usadas;
  mesma chave em várias linhas; mesma chave em competências diferentes (refaturamento).
- **Rótulo**: 1ª regra de `GRUPOS_PROCEDIMENTO` que casa com o procedimento; consultas
  viram `consulta: <especialidade>`. Não há diagnóstico: o **CID está ~0% preenchido**.
- **Sentinela**: o DRG diz **quem** tem câncer (pulmão/próstata/colorretal — por grupo de
  sistema, é aproximação); a **data** é o 1º evento oncológico do paciente no requisitante.
  Grupos: `cancer`, `cancer_sem_data` (DRG sem evento oncológico), `onco_sem_drg`
  (evento oncológico sem DRG de câncer — ex.: tratado só em ambulatório), `controle`.

## Limitações conhecidas

- DRG só existe para quem **internou**: câncer tratado só em ambulatório cai em
  `onco_sem_drg`, não em `cancer`.
- Sem CID, "gripe" ou "glicose alta" não existem como evento — há o **procedimento**
  (ex.: `glicemia` = exame pedido, sem o resultado).
- Na amostra local as views são recortes independentes: quase nenhum paciente com DRG
  de câncer tem eventos, então o Sankey fica vazio. Na base cheia isso não ocorre.
