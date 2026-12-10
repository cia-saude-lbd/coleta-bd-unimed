"""Processamento de custo: view do requisitante (a mesma do clínico) -> procedimentos (todos os itens,
com seu custo corrigido pela inflação), em
CUSTOS_PASTA. As etapas, a tabela de pacientes e a identificação dos 3 cânceres
(DRG + CID) são as do pipeline do core: o grupo de cada paciente é o mesmo do clínico.
Depois dos pacientes, grava as séries de custo (por paciente, por mês e ano, e por câncer) em series/.
A inflação pode ser refeita sozinha, sem ler as views: write_inflation() (`main.py cost inflation`)."""
import json
import os

import pandas as pd

from trajectories.config.storage import PROCEDURE_SUMMARY_COLUMNS, ROWS_PER_BLOCK
from trajectories.core.pipeline import PipelineBase, log
from trajectories.domains.cost.build.inflation import add_inflation, inflation_table
from trajectories.domains.cost.build.procedures import SOURCE_COLUMNS, ProcedureBuilder, sort_items, summary_per_patient
from trajectories.domains.cost.build.series import write_series

INFLATION_KEY = "inflacao"           # no manifesto: a inflação aplicada no custo dos procedimentos


class CostPipeline(PipelineBase):
    PROCESSING = "cost"
    SOURCE_COLUMNS = SOURCE_COLUMNS
    SUMMARY_COLUMNS = PROCEDURE_SUMMARY_COLUMNS
    SUMMARY_READ_COLUMNS = ["id_pessoa", "data", "custo", "oncologico", "rotulo"]
    N_ITEMS = "n_procedimentos"

    def __init__(self, cfg=None):
        super().__init__(cfg)
        self.inflation = inflation_table(self.cfg.inflation_index, self.cfg.inflation_base_month)

    def builder(self, report):
        return ProcedureBuilder(self.cfg, report)

    def consolidate(self, items, report):
        # refeita aqui, como a categoria: meses em _staging sem a inflação (ou com outra) também valem
        return add_inflation(sort_items(items), self.inflation)

    def summarize(self, items):
        return summary_per_patient(items)

    def after_patients(self, patients):
        write_series(self.layout, self.cfg.n_buckets, patients, list(self.cfg.drg_cancers))
        log("cost series saved")

    def _save_inflation(self):
        """Registra a inflação aplicada nos procedimentos: a tabela em inflacao.parquet e as regras no
        manifesto."""
        self.inflation.to_parquet(self.layout.inflation, index=False)
        manifest = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
        manifest[INFLATION_KEY] = self.cfg.inflation_rules()
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return manifest

    def run(self, force=False, months=None, clean_staging=False):
        super().run(force=force, months=months, clean_staging=clean_staging)
        return self._save_inflation()

    def rebuild_patients(self):
        manifest = super().rebuild_patients()
        if manifest.get(INFLATION_KEY) != self.cfg.inflation_rules():
            log("WARNING: the inflation in the procedures differs from the current rules: run `cost inflation`")
        return manifest

    def write_inflation(self):
        """Refaz só o custo corrigido, sem ler as views: em cada bucket de procedimentos, custo =
        custo_tabela × fator do mês (processamento de antes da inflação: o custo gravado é o de tabela); depois
        o custo_total dos pacientes e as séries. Não mexe nas outras colunas, nos detalhes nem na data do
        manifesto (o impact não relê o recebedor). Para quando muda a inflação (rules.INFLATION_INDEX,
        rules.INFLATION_BASE_MONTH ou config/ipca_mensal.csv)."""
        if not self.layout.manifest.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        log(f"inflation ({self.cfg.inflation_index}, base {self.cfg.inflation_base_month}) in {self.cfg.output}")
        totals = []
        for b in range(self.cfg.n_buckets):
            path = self.layout.items_bucket(b)
            if not path.exists():
                continue
            items = add_inflation(pd.read_parquet(path), self.inflation)
            tmp = path.with_name(path.name + ".tmp")       # se cair no meio, o arquivo antigo fica inteiro
            items.to_parquet(tmp, index=False, row_group_size=ROWS_PER_BLOCK)
            os.replace(tmp, path)
            totals.append(items.groupby("id_pessoa")["custo"].sum(min_count=1))
            log(f"inflation {b + 1}/{self.cfg.n_buckets}: {len(items):,} procedures")
        patients = pd.read_parquet(self.layout.patients)
        total = pd.concat(totals) if totals else pd.Series(dtype="float64")
        patients["custo_total"] = patients["id_pessoa"].map(total)     # como em summary_per_patient
        patients.to_parquet(self.layout.patients, index=False)
        self.after_patients(patients)
        manifest = self._save_inflation()
        log("done")
        return manifest
