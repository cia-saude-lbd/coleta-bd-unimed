"""What the processings save and where — the contract between build and query.
Clinical: <output> = TRAJETORIAS_PASTA, rows in eventos/. Cost: <output> = PROCEDIMENTOS_PASTA, rows
in procedimentos/. The rest of the structure is the same. File, folder and column names are data
already saved on the server: they stay in Portuguese.

    <output>/
      eventos/bucket=BB.parquet     1 row per event (clinical) — or procedimentos/ (cost)
      pacientes.parquet             1 row per patient (summary + dimensions + sentinel)
      detalhes/<table>/bucket=BB/   per patient: pessoa, endereco, drg (original view rows),
                                    comorbidades and programas (the comorbidades view, cleaned and split)
      qualidade.json                what was dropped/collapsed/removed
      manifesto.json                rules used, billing months, totals
      _regras.json                  signature of the rules of the last processing
      _staging/bucket=BB/YYYY-MM.parquet   rows per month (intermediate)
      _staging/_meses/YYYY-MM.json         report of the month = "done" marker
      _cache/                       query pre-computations (e.g. Sankey base); can be deleted
      series/                       cost only: mensal/ and anual/ (bucket=BB.parquet, 1 row per
                                    patient and period) and por_cancer_mensal/_anual.parquet (all
                                    patients of each cancer summed)
"""
from dataclasses import dataclass
from pathlib import Path


# Changed what is saved (not the rules)? Bump the version: the pipeline requires --force.
FORMAT_VERSION = 6

DETAIL_VIEWS = ("pessoa", "endereco", "drg", "comorbidades")                # views read
DETAIL_TABLES = ("pessoa", "endereco", "drg", "comorbidades", "programas")  # what goes to detalhes/

COMORBIDITY_COLUMNS = ["id_pessoa", "data", "comorbidade", "classificacao"]
PROGRAM_COLUMNS = ["id_pessoa", "programa", "data", "cid", "lesao_orgao_alvo", "categoria_lesao",
                   "data_lesao", "atencao_domiciliar", "outros"]

# Small blocks (row groups) + file sorted by id_pessoa: reading 1 patient reads 1 block.
ROWS_PER_BLOCK = 65_536

KEY = ["id_pessoa", "data", "id_solic", "cod_prod_med"]   # identifies an event

EVENT_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo",
                 "especialidade", "tipo_atendimento", "rotulo", "oncologico",
                 "valor_unitario", "id_prestador", "tipo_registro", "n_linhas",
                 "competencia_mes"]

EVENT_SUMMARY_COLUMNS = ["id_pessoa", "n_eventos", "n_dias_com_evento", "primeiro_evento",
                         "ultimo_evento", "valor_total", "primeiro_onco_data", "primeiro_onco_evento"]

# Cost (requisitante -> procedures): all items, each with its cost (no quantity in the view).
PROCEDURE_COLUMNS = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo", "rotulo",
                     "oncologico", "custo", "tipo_atendimento", "local_atendimento", "tipo_registro", "cid",
                     "id_prestador", "especialidade", "tipo_prestador", "competencia_mes"]

PROCEDURE_SUMMARY_COLUMNS = ["id_pessoa", "n_procedimentos", "n_dias_com_procedimento", "primeiro_procedimento",
                             "ultimo_procedimento", "custo_total", "n_sem_valor", "primeiro_onco_data",
                             "primeiro_onco_evento"]

ITEM_COLUMNS = {"eventos": EVENT_COLUMNS, "procedimentos": PROCEDURE_COLUMNS}

# Cost series (cost only). Period "month" -> column "mes" (1st day of the month); "year" -> "ano".
PERIOD_COLUMN = {"month": "mes", "year": "ano"}
PERIOD_FOLDER = {"month": "mensal", "year": "anual"}
SERIES_MEASURES = ["custo", "custo_oncologico", "n_procedimentos", "n_sem_valor"]
SERIES_COLUMNS = {p: ["id_pessoa", c, *SERIES_MEASURES] for p, c in PERIOD_COLUMN.items()}
COST_BY_CANCER_COLUMNS = {p: ["cancer", c, *SERIES_MEASURES, "n_pacientes"] for p, c in PERIOD_COLUMN.items()}


@dataclass(frozen=True)
class OutputLayout:
    root: Path
    items_name: str = "eventos"          # "procedimentos" in cost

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

    def detail_bucket(self, table, b):
        return self.root / "detalhes" / table / f"bucket={int(b):02d}"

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
