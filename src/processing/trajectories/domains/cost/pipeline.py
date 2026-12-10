"""Processamento de custo: view do requisitante (a mesma do clínico) -> procedimentos (todos os itens,
com seu custo), em
CUSTOS_PASTA. As etapas, a tabela de pacientes e a identificação dos 3 cânceres
(DRG + CID) são as do pipeline do core: o grupo de cada paciente é o mesmo do clínico.
Depois dos pacientes, grava as séries de custo (por paciente, por mês e ano, e por câncer, com o custo
corrigido pela inflação) em series/. As séries podem ser refeitas sozinhas: rebuild_series()
(`main.py cost series`)."""
import pandas as pd

from trajectories.config.storage import PROCEDURE_SUMMARY_COLUMNS
from trajectories.core.pipeline import PipelineBase, log
from trajectories.domains.cost.build.inflation import inflation_table
from trajectories.domains.cost.build.procedures import SOURCE_COLUMNS, ProcedureBuilder, sort_items, summary_per_patient
from trajectories.domains.cost.build.series import write_series


class CostPipeline(PipelineBase):
    PROCESSING = "cost"
    SOURCE_COLUMNS = SOURCE_COLUMNS
    SUMMARY_COLUMNS = PROCEDURE_SUMMARY_COLUMNS
    SUMMARY_READ_COLUMNS = ["id_pessoa", "data", "custo", "oncologico", "rotulo"]
    N_ITEMS = "n_procedimentos"

    def builder(self, report):
        return ProcedureBuilder(self.cfg, report)

    def consolidate(self, items, report):
        return sort_items(items)

    def summarize(self, items):
        return summary_per_patient(items)

    def after_patients(self, patients):
        inflation = inflation_table(self.cfg.inflation_index, self.cfg.inflation_base_month)
        write_series(self.layout, self.cfg.n_buckets, patients, list(self.cfg.drg_cancers), inflation)
        log("cost series saved")

    def rebuild_series(self):
        """Refaz só as séries de custo, com a inflação, a partir dos procedimentos e pacientes gravados (não
        lê as views nem mexe nas linhas, nos pacientes e nos detalhes). Para quando muda a inflação
        (rules.INFLATION_INDEX, rules.INFLATION_BASE_MONTH ou config/ipca_mensal.csv). Devolve a tabela da
        inflação usada."""
        if not self.layout.patients.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        log(f"cost series in {self.cfg.output}")
        self.after_patients(pd.read_parquet(self.layout.patients))
        log("done")
        return pd.read_parquet(self.layout.inflation)
