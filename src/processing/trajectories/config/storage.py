"""O que os processamentos gravam e onde — o contrato entre construção e consulta.
Clinical: <output> = TRAJETORIAS_PASTA, linhas em eventos/. Cost: <output> = CUSTOS_PASTA, linhas
em procedimentos/. O resto da estrutura é igual. Nomes de arquivo, pasta e coluna são dados já
gravados no servidor: ficam em português.

    <output>/
      eventos/bucket=BB.parquet     1 linha por evento (clinical) — ou procedimentos/ (cost)
      pacientes.parquet             1 linha por paciente (resumo + dimensões + sentinela)
      inflacao.parquet              só cost: o fator da inflação de cada mês (custo = custo_tabela × fator)
      precos_publicos/              só cost: preço público de medicamento e material (`cost prices`)
      imputacao/                    só cost: quantidade da executante e manifesto da imputação (`cost impute`)
      detalhes/<table>/bucket=BB/   por paciente: pessoa, drg (linhas originais da view),
                                    comorbidades e programas (a view comorbidades, limpa e separada)
      qualidade.json                o que foi descartado/colapsado/removido
      manifesto.json                regras usadas, competências, totais
      _regras.json                  assinatura das regras do último processamento
      _staging/bucket=BB/YYYY-MM.parquet   linhas por mês (intermediário)
      _staging/_meses/YYYY-MM.json         relatório do mês = marcador de "pronto"
      _cache/                       pré-cálculos da consulta (ex.: base do Sankey); pode ser apagado
      series/                       só cost: diario/, mensal/ e anual/ (bucket=BB.parquet, 1 linha
                                    por paciente e período; bottom-up: mensal = soma do diário, anual
                                    = soma do mensal) e por_cancer_mensal/_anual.parquet (todos os
                                    pacientes de cada câncer somados)
"""
from dataclasses import dataclass
from pathlib import Path


# Mudou o que é gravado (não as regras)? Suba a versão: o pipeline passa a exigir --force.
FORMAT_VERSION = 6

DETAIL_VIEWS = ("pessoa", "drg", "comorbidades")               # views lidas (endereco não: fora da previsão)

COMORBIDITY_COLUMNS = ["id_pessoa", "data", "comorbidade", "classificacao"]
PROGRAM_COLUMNS = ["id_pessoa", "programa", "data", "cid", "lesao_orgao_alvo", "categoria_lesao",
                   "data_lesao", "atencao_domiciliar", "outros"]

# Blocos pequenos (row groups) + arquivo ordenado por id_pessoa: ler 1 paciente lê 1 bloco.
ROWS_PER_BLOCK = 65_536

KEY = ["id_pessoa", "data", "id_solic", "cod_prod_med"]   # identifica um evento

# `categoria` (grupo de grupos dos rótulos, nos eventos e nos procedimentos) não muda a FORMAT_VERSION:
# processamentos antigos ganham a coluna com `main.py <processamento> categories`, sem reprocessar.
EVENT_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo",
                 "especialidade", "tipo_atendimento", "rotulo", "categoria", "oncologico",
                 "id_prestador", "tipo_registro", "n_linhas",
                 "competencia_mes"]

EVENT_SUMMARY_COLUMNS = ["id_pessoa", "n_eventos", "n_dias_com_evento", "primeiro_evento",
                         "ultimo_evento", "primeiro_onco_data", "primeiro_onco_evento"]

# Cost (requisitante -> procedimentos): todos os itens, cada um com seu custo (a view não tem quantidade).
# custo = o corrigido pela inflação de (custo_tabela + custo_impu_med_mat); custo_tabela = o preço da view;
# custo_impu_med_mat = o custo imputado de medicamento e material (preço público × qtd_impu_med_mat,
# `main.py cost impute`); qtd_impu_med_mat = a quantidade usada (1 quando não veio da executante);
# qtd_veio_da_executante = True se a quantidade é a da executante (False: o item não ligou ou é cobrado em
# fração e conta 1). Nenhuma delas muda a FORMAT_VERSION: processamentos antigos ganham custo_tabela com
# `main.py cost inflation` e as três da imputação (vazias) também; `cost impute` as preenche, sem reprocessar.
PROCEDURE_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo", "rotulo",
                     "categoria", "oncologico", "custo", "custo_tabela", "custo_impu_med_mat", "qtd_impu_med_mat",
                     "qtd_veio_da_executante",
                     "tipo_atendimento", "local_atendimento",
                     "tipo_registro", "cid",
                     "id_prestador", "especialidade", "tipo_prestador", "competencia_mes"]

PROCEDURE_SUMMARY_COLUMNS = ["id_pessoa", "n_procedimentos", "n_dias_com_procedimento", "primeiro_procedimento",
                             "ultimo_procedimento", "custo_total", "n_sem_valor", "primeiro_onco_data",
                             "primeiro_onco_evento"]

ITEM_COLUMNS = {"eventos": EVENT_COLUMNS, "procedimentos": PROCEDURE_COLUMNS}

# Séries de custo (só cost). Período "day" -> coluna "dia"; "month" -> "mes" (1º dia do mês);
# "year" -> "ano". O custo por câncer (gráfico do app) é só por mês e ano.
PERIOD_COLUMN = {"day": "dia", "month": "mes", "year": "ano"}
PERIOD_FOLDER = {"day": "diario", "month": "mensal", "year": "anual"}
BY_CANCER_PERIODS = ("month", "year")
SERIES_MEASURES = ["custo", "custo_oncologico", "n_procedimentos", "n_sem_valor"]
SERIES_COLUMNS = {p: ["id_pessoa", c, *SERIES_MEASURES] for p, c in PERIOD_COLUMN.items()}
COST_BY_CANCER_COLUMNS = {p: ["cancer", PERIOD_COLUMN[p], *SERIES_MEASURES, "n_pacientes"] for p in BY_CANCER_PERIODS}

# Embeddings dos procedimentos (só cost, opcional: `main.py cost embeddings`), um mapa por modelo x
# agrupamento em embeddings/<modelo>_<agrupamento>/: 1 linha por código usado nos pacientes com câncer, com
# o custo somado nesses pacientes, o grupo da descrição e a posição no gráfico 2D. Grupo 0 = sem tópico
# (só no bertopic: o código não se encaixa em nenhum grupo).
NO_TOPIC_CLUSTER = 0
# os números de cada código em cada câncer (os 3 juntos e cada um): o app filtra o mapa pelo câncer
PROCEDURE_BY_CANCER_COLUMNS = ["cod_prod_med", "cancer", "n_itens", "n_itens_com_valor", "n_pacientes",
                               "custo_total"]
PROCEDURE_EMBEDDING_COLUMNS = ["cod_prod_med", "procedimento", "tipo", "rotulo", "categoria", "n_itens",
                               "n_itens_com_valor", "n_pacientes", "custo_total",
                               "preco_unitario", "cluster", "cluster_nome", "distancia_centro", "x", "y",
                               "z_preco_cluster", "razao_preco_cluster", "destoa"]


@dataclass(frozen=True)
class OutputLayout:
    root: Path
    items_name: str = "eventos"          # "procedimentos" no cost

    @property
    def items_dir(self):
        return self.root / self.items_name

    @property
    def staging_dir(self):
        return self.root / "_staging"

    # linhas da view da instituição (só pacientes com câncer), por mês: retomável e mantida entre
    # execuções enquanto as regras de _linhas/_regras.json não mudam
    @property
    def rows_root(self):
        return self.root / "_linhas"

    @property
    def rows_rules(self):
        return self.rows_root / "_regras.json"

    def rows_bucket(self, view, b):
        return self.rows_root / view / f"bucket={int(b):02d}"

    def rows_marker(self, view, ym):
        return self.rows_root / view / "_meses" / f"{ym}.json"

    def rows_dimensions(self, view, name, ym):
        return self.rows_root / view / "_dimensoes" / name / f"{ym}.parquet"

    @property
    def months_dir(self):
        return self.staging_dir / "_meses"

    @property
    def patients(self):
        return self.root / "pacientes.parquet"

    @property
    def quality(self):
        return self.root / "qualidade.json"

    @property
    def manifest(self):
        return self.root / "manifesto.json"

    @property
    def rules(self):
        return self.root / "_regras.json"

    @property
    def details_dir(self):
        return self.root / "detalhes"

    def detail_bucket(self, table, b):
        return self.details_dir / table / f"bucket={int(b):02d}"

    def series_bucket(self, period, b):
        return self.root / "series" / PERIOD_FOLDER[period] / f"bucket={int(b):02d}.parquet"

    def cost_by_cancer(self, period):
        return self.root / "series" / f"por_cancer_{PERIOD_FOLDER[period]}.parquet"

    @property
    def inflation(self):
        return self.root / "inflacao.parquet"

    def items_bucket(self, b):
        return self.items_dir / f"bucket={int(b):02d}.parquet"

    # só cost, opcional (main.py cost embeddings): um mapa por modelo x agrupamento, 1 linha por código
    @property
    def embeddings_dir(self):
        return self.root / "embeddings"

    def procedure_embeddings(self, run):
        return self.embeddings_dir / run / "procedimentos.parquet"

    def embeddings_manifest(self, run):
        return self.embeddings_dir / run / "manifesto.json"

    def procedure_embeddings_by_cancer(self, run):
        return self.embeddings_dir / run / "por_cancer.parquet"

    def staging_bucket(self, b):
        return self.staging_dir / f"bucket={int(b):02d}"

    def cache(self, name):
        return self.root / "_cache" / name

    def month_marker(self, ym):
        return self.months_dir / f"{ym}.json"

    @staticmethod
    def bucket_of(id_pessoa, n_buckets):
        return int(id_pessoa) % int(n_buckets)


# ---------------------------------------------------------------- impact (PP2)
# Impacto dos prestadores: <output> = IMPACTOS_PASTA. Lê os procedimentos do custo já processado (todos
# os pacientes, como o custo e o clínico) e grava só agregados (nenhuma linha de item). A variabilidade
# entre prestadores é só dos pacientes com um dos 3 cânceres:
#
#   <output>/
#     pacientes.parquet                      TODOS os pacientes: câncer, internado, 1ª internação (sentinela)
#     internacoes/bucket=BB.parquet          TODAS as internações: início, fim, dias, diárias, custo
#     prestador_procedimento/<visao>/<mensal|anual>/ano=AAAA.parquet
#                                            prestador x procedimento x período x câncer x recorte: custo
#                                            total, pacientes, custo médio por paciente e desvio
#     variabilidade/<visao>/<mensal|anual>.parquet
#                                            procedimento x período x câncer x recorte: o custo médio por
#                                            paciente comparado entre os prestadores
#     prestadores.parquet, procedimentos.parquet   dimensões (tipo/especialidade; descrição/rótulo)
#     qualidade.json, manifesto.json, _regras.json
#     _staging/                              parciais por bucket (intermediário)
# Coluna cancer: pulmao, prostata, colorretal e "3 cânceres" (os três juntos, cada paciente uma vez);
# quem tem 2 cânceres entra nos dois.
# Visões de prestador: requisitante = o profissional (quem pediu; lido dos procedimentos do custo) e
# recebedor = a instituição (quem recebeu o pagamento; lido da view). Medido no bucket 0: o executante é
# 73% médicos (repetiria o profissional); o recebedor é 100% instituição e sempre tem prestador.
IMPACT_VIEWS = ("requisitante", "recebedor")
INSTITUTION_VIEW = "recebedor"
# coluna recorte: dois filtros em cascata. 1º o paciente: todos (geral), não internado ou internado (teve
# alguma internação). 2º, só para o internado, o item: feito durante uma internação dele ou fora dela.
CUTS = ("geral", "paciente_nao_internado", "paciente_internado", "internado_na_internacao",
        "internado_fora_internacao")
# Períodos do impacto: mês, ano e a janela de N meses a partir da 1ª internação (sentinela de internação;
# só pacientes internados com a janela inteira nos dados). Na janela todos são internados: o geral e o item.
IMPACT_PERIOD_COLUMN = {"month": "mes", "year": "ano", "window": "janela_meses"}
IMPACT_PERIOD_FOLDER = {"month": "mensal", "year": "anual", "window": "janela_internacao"}
WINDOW_CUTS = ("geral", "internado_na_internacao", "internado_fora_internacao")

HOSPITALIZATION_COLUMNS = ["id_pessoa", "n_internacao", "inicio", "fim", "dias", "dias_com_item", "n_diarias",
                           "n_itens", "custo"]
IMPACT_PATIENT_COLUMNS = ["id_pessoa", "grupo", "tipo_cancer", "cancer_pulmao", "cancer_prostata",
                          "cancer_colorretal", "sentinela_data", "paciente_internado", "primeira_internacao",
                          "n_internacoes", "dias_internado", "janela_internacao_completa",
                          "custo_janela_internacao"]
PROVIDER_KEYS = ["visao", "cancer", "recorte", "id_prestador", "cod_prod_med"]
# custo médio por paciente = custo médio por item x itens por paciente: separa preço de quantidade
PROVIDER_PROCEDURE_COLUMNS = {p: [*PROVIDER_KEYS, c, "custo_total", "n_itens", "n_pacientes",
                                  "custo_medio_paciente", "desvio_padrao_paciente", "custo_medio_item",
                                  "itens_por_paciente"] for p, c in IMPACT_PERIOD_COLUMN.items()}
VARIABILITY_COLUMNS = {p: ["visao", "cancer", "recorte", "cod_prod_med", c, "n_prestadores",
                           "n_pacientes", "custo_total", "custo_medio_paciente", "media_entre_prestadores",
                           "mediana_entre_prestadores", "desvio_entre_prestadores", "cv_entre_prestadores",
                           "p10", "p90", "razao_p90_p10"] for p, c in IMPACT_PERIOD_COLUMN.items()}
PROVIDER_COLUMNS = ["visao", "id_prestador", "tipo_prestador", "especialidade", "n_pacientes", "n_procedimentos",
                    "n_itens", "custo_total"]
PROCEDURE_COLUMNS_DIM = ["cod_prod_med", "procedimento", "rotulo", "categoria", "tipo", "n_descricoes"]


@dataclass(frozen=True)
class ImpactLayout:
    root: Path

    @property
    def patients(self):
        return self.root / "pacientes.parquet"

    def hospitalizations_bucket(self, b):
        return self.root / "internacoes" / f"bucket={int(b):02d}.parquet"

    def provider_procedure_dir(self, view, period):
        return self.root / "prestador_procedimento" / view / IMPACT_PERIOD_FOLDER[period]

    def provider_procedure(self, view, period, year=None):
        """Mês e ano: 1 arquivo por ano. Janela da internação: 1 arquivo só."""
        if period == "window":
            return self.root / "prestador_procedimento" / view / f"{IMPACT_PERIOD_FOLDER[period]}.parquet"
        return self.provider_procedure_dir(view, period) / f"ano={int(year)}.parquet"

    def variability(self, view, period):
        return self.root / "variabilidade" / view / f"{IMPACT_PERIOD_FOLDER[period]}.parquet"

    def sankey(self, view):
        """Base do Sankey dos prestadores: paciente x período em volta da 1ª internação x prestador."""
        return self.root / "sankey" / f"{view}.parquet"

    @property
    def providers(self):
        return self.root / "prestadores.parquet"

    @property
    def procedures(self):
        return self.root / "procedimentos.parquet"

    @property
    def staging_dir(self):
        return self.root / "_staging"

    # linhas da view da instituição (só pacientes com câncer), por mês: retomável e mantida entre
    # execuções enquanto as regras de _linhas/_regras.json não mudam
    @property
    def rows_root(self):
        return self.root / "_linhas"

    @property
    def rows_rules(self):
        return self.rows_root / "_regras.json"

    def rows_bucket(self, view, b):
        return self.rows_root / view / f"bucket={int(b):02d}"

    def rows_marker(self, view, ym):
        return self.rows_root / view / "_meses" / f"{ym}.json"

    def rows_dimensions(self, view, name, ym):
        return self.rows_root / view / "_dimensoes" / name / f"{ym}.parquet"

    def staging(self, name, b):
        return self.staging_dir / name / f"bucket={int(b):02d}.parquet"

    @property
    def quality(self):
        return self.root / "qualidade.json"

    @property
    def manifest(self):
        return self.root / "manifesto.json"

    @property
    def rules(self):
        return self.root / "_regras.json"
