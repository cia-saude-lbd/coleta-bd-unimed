"""Resumo da limpeza do processamento de custo: o resumo do core + as etapas de procedimentos. Diferente
dos eventos, nada é colapsado: só as etapas que todo processamento tem (e o filtro de tipo de item,
vazio por padrão)."""
from trajectories.core.query.cleaning import ROW_STAGES, CleaningSummary

# Etapas na ordem em que acontecem (core/build/rows.py e cost/build/procedures.py).
PROCEDURE_STAGES = ROW_STAGES + [
    ("descartado_tipo_item", "Tipo de item", "fora dos tipos configurados (padrão: entram todos)"),
]


class ProcedureCleaning(CleaningSummary):
    STAGES = PROCEDURE_STAGES
    FINAL_LABEL = "Procedimentos finais"
    ITEMS_KEY = "n_procedimentos"
    GENERATED = ("procedimentos_gerados", "procedimentos_sem_valor", "procedimentos_estorno")
