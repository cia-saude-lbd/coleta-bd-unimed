"""O que os processamentos gravam e onde — o contrato entre construção e consulta.
Clinical: <output> = TRAJETORIAS_PASTA, linhas em eventos/. Cost: <output> = PROCEDIMENTOS_PASTA, linhas
em procedimentos/. O resto da estrutura é igual. Nomes de arquivo, pasta e coluna são dados já
gravados no servidor: ficam em português.

    <output>/
      eventos/bucket=BB.parquet     1 linha por evento (clinical) — ou procedimentos/ (cost)
      pacientes.parquet             1 linha por paciente (resumo + dimensões + sentinela)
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

EVENT_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo",
                 "especialidade", "tipo_atendimento", "rotulo", "oncologico",
                 "id_prestador", "tipo_registro", "n_linhas",
                 "competencia_mes"]

EVENT_SUMMARY_COLUMNS = ["id_pessoa", "n_eventos", "n_dias_com_evento", "primeiro_evento",
                         "ultimo_evento", "primeiro_onco_data", "primeiro_onco_evento"]

# Cost (requisitante -> procedimentos): todos os itens, cada um com seu custo (a view não tem quantidade).
PROCEDURE_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo", "rotulo",
                     "oncologico", "custo", "tipo_atendimento", "local_atendimento", "tipo_registro", "cid",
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

    def items_bucket(self, b):
        return self.items_dir / f"bucket={int(b):02d}.parquet"

    def staging_bucket(self, b):
        return self.staging_dir / f"bucket={int(b):02d}"

    def cache(self, name):
        return self.root / "_cache" / name

    def month_marker(self, ym):
        return self.months_dir / f"{ym}.json"

    @staticmethod
    def bucket_of(id_pessoa, n_buckets):
        return int(id_pessoa) % int(n_buckets)
