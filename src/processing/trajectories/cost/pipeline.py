"""Cost processing: requisitante view (the same as the clinical one) -> procedures (all items, with
their cost), in
PROCEDIMENTOS_PASTA. The stages, the patients table and the identification of the 3 cancers
(DRG + CID) are the core pipeline's: each patient's group is the same as in the clinical one.
After the patients, saves the cost series (per patient, per month and year, and per cancer) in
series/."""
from trajectories.config.storage import PROCEDURE_SUMMARY_COLUMNS
from trajectories.core.pipeline import PipelineBase, log
from trajectories.cost.build.procedures import SOURCE_COLUMNS, ProcedureBuilder, sort_items, summary_per_patient
from trajectories.cost.build.series import write_series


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
