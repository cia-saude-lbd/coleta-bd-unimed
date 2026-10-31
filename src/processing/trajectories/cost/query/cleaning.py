"""Cleaning summary of the cost processing: the core summary + the procedure stages. Unlike the events,
nothing is collapsed: only the stages every processing has (and the item-type filter, empty by default)."""
from trajectories.core.query.cleaning import ROW_STAGES, CleaningSummary

# Stages in the order they happen (core/build/rows.py and cost/build/procedures.py).
PROCEDURE_STAGES = ROW_STAGES + [
    ("descartado_tipo_item", "Tipo de item", "fora dos tipos configurados (padrão: entram todos)"),
]


class ProcedureCleaning(CleaningSummary):
    STAGES = PROCEDURE_STAGES
    FINAL_LABEL = "Procedimentos finais"
    ITEMS_KEY = "n_procedimentos"
    GENERATED = ("procedimentos_gerados", "procedimentos_sem_valor", "procedimentos_estorno")
