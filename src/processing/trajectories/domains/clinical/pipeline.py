"""Processamento clínico: view do requisitante -> eventos clínicos (consultas, exames, honorários e
tudo que é oncológico), deduplicados, em TRAJETORIAS_PASTA. As etapas são as do pipeline do core."""
from trajectories.domains.clinical.build.events import (SOURCE_COLUMNS, EventBuilder, dedup_across_billing_months,
                                                summary_per_patient)
from trajectories.config.storage import EVENT_SUMMARY_COLUMNS
from trajectories.core.pipeline import PipelineBase


class ClinicalPipeline(PipelineBase):
    PROCESSING = "clinical"
    SOURCE_COLUMNS = SOURCE_COLUMNS
    SUMMARY_COLUMNS = EVENT_SUMMARY_COLUMNS
    SUMMARY_READ_COLUMNS = ["id_pessoa", "data", "valor_unitario", "oncologico", "rotulo"]
    N_ITEMS = "n_eventos"

    def builder(self, report):
        return EventBuilder(self.cfg, report)

    def consolidate(self, items, report):
        return dedup_across_billing_months(items, report)

    def summarize(self, items):
        return summary_per_patient(items)
