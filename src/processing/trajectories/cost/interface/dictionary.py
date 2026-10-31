"""What each column shown in the cost app is (tooltip on the header; descriptions in Portuguese).
What is not here comes from the clinical dictionary (shared columns: patients, dates, prefixes)."""
from trajectories.clinical.interface import dictionary as clinical

DESCRIPTIONS = {
    # --- procedures (requisitante view, the same as the clinical events)
    "data": "Data do atendimento (dat_atendimento)",
    "especialidade": "Especialidade do médico que pediu (nom_especialidade_prestador_req)",
    "id_prestador": "Identificador do médico/prestador que pediu",
    "tipo_prestador": "Tipo do prestador que pediu (dsc_tipo_prestador_req)",
    "local_atendimento": "Local do atendimento (dsc_tipo_local_atend)",
    "rotulo": "Categoria do item pelas regras do processamento (as mesmas do clínico); "
              "sem regra = outros: <tipo>",
    "oncologico": "Procedimento ou especialidade oncológica (a mesma regra do clínico)",
    "custo": "Valor do item em R$ (vlr_unid_proced; o requisitante não tem quantidade: cada linha é 1 item). "
             "Vazio quando a view traz -1 (sem valor: sempre em material, medicamento, taxa, diária e gabarito)",
    "cid": "CID informado na linha (id_diag_cid), sem ponto",
    "competencia_mes": "Mês de faturamento (competência) da linha",

    # --- cost series
    "mes": "Mês do atendimento",
    "ano": "Ano do atendimento",
    "custo_oncologico": "Parte do custo que vem de procedimentos oncológicos, em R$",
    "n_procedimentos": "Nº de procedimentos (linhas) no período",
    "n_sem_valor": "Nº de procedimentos sem valor no período (não entram no custo)",
    "n_pacientes": "Nº de pacientes com algum procedimento no período",
    "cancer": "Tipo de câncer; \"3 cânceres\" = os 3 juntos, cada paciente uma vez só",

    # --- patient
    "n_dias_com_procedimento": "Nº de dias diferentes com algum procedimento",
    "primeiro_procedimento": "Data do primeiro procedimento",
    "ultimo_procedimento": "Data do último procedimento",
    "custo_total": "Soma do custo conhecido de todos os procedimentos, em R$",
    "primeiro_onco_data": "Data do primeiro procedimento oncológico",
    "primeiro_onco_evento": "Rótulo do primeiro procedimento oncológico",
}


def description(column):
    return DESCRIPTIONS.get(column) or clinical.description(column)


def columns(df, formats=None, **specific):
    """column_config with a tooltip on every column of `df` (see clinical.interface.dictionary.columns)."""
    return clinical.columns(df, formats, **{**{c: DESCRIPTIONS[c] for c in df.columns if c in DESCRIPTIONS},
                                            **specific})
