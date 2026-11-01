"""Processamento de custo: view do requisitante (a mesma do clínico) -> procedimentos (todos os itens,
com seu custo), em
PROCEDIMENTOS_PASTA. As etapas, a tabela de pacientes e a identificação dos 3 cânceres
(DRG + CID) são as do pipeline do core: o grupo de cada paciente é o mesmo do clínico.
Depois dos pacientes, grava as séries de custo (por paciente, por mês e ano, e por câncer) em
series/."""
from trajectories.config.storage import PROCEDURE_SUMMARY_COLUMNS
from trajectories.core.pipeline import PipelineBase, log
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
        write_series(self.layout, self.cfg.n_buckets, patients, list(self.cfg.drg_cancers))
        log("cost series saved")
