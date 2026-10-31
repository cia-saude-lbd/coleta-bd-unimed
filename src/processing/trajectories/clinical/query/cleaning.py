"""Cleaning summary of the clinical processing: the core summary + the event stages."""
from trajectories.core.query.cleaning import ROW_STAGES, CleaningSummary

# Stages in the order they happen (core/build/rows.py and clinical/build/events.py).
EVENT_STAGES = ROW_STAGES + [
    ("descartado_item_nao_clinico", "Item não clínico",
     "material, medicamento, taxa ou diária que não é oncológico"),
    ("dup_eventos_colapsados", "Evento repetido",
     "mesmo paciente, data, id_solic e procedimento em várias linhas (fica 1, com n_linhas)"),
    ("dup_entre_competencias", "Refaturamento", "mesmo evento em mais de uma competência (fica a 1ª)"),
]


class EventCleaning(CleaningSummary):
    STAGES = EVENT_STAGES
    FINAL_LABEL = "Eventos finais"
    ITEMS_KEY = "n_eventos"
    GENERATED = ("eventos_gerados",)
