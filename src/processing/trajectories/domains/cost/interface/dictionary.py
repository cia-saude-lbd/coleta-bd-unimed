"""O que é cada coluna mostrada no app de custo (tooltip do cabeçalho; descrições em português).
O que não está aqui vem do dicionário clínico (colunas compartilhadas: pacientes, datas, prefixos)."""
from trajectories.domains.clinical.interface import dictionary as clinical

DESCRIPTIONS = {
    # --- procedimentos (view do requisitante, a mesma dos eventos clínicos)
    "data": "Data do atendimento (dat_atendimento)",
    "especialidade": "Especialidade do médico que pediu (nom_especialidade_prestador_req)",
    "id_prestador": "Identificador do médico/prestador que pediu",
    "tipo_prestador": "Tipo do prestador que pediu (dsc_tipo_prestador_req)",
    "local_atendimento": "Local do atendimento (dsc_tipo_local_atend)",
    "rotulo": "Categoria do item pelas regras do processamento (as mesmas do clínico); "
              "sem regra = outros: <tipo> (honorário sem regra = cirurgia e procedimentos)",
    "oncologico": "Procedimento ou especialidade oncológica (a mesma regra do clínico)",
    "custo": "Custo do item em R$, corrigido pela inflação: (custo_tabela + custo_impu_med_mat) × fator do mês "
             "(IPCA do IBGE, fator 1 em jan/2015; ver inflacao.parquet). Vazio quando a view traz -1 (sem valor: "
             "sempre em material, medicamento, taxa, diária e gabarito) e o item não tem custo imputado",
    "custo_tabela": "Valor de tabela do item em R$, como veio da view (vlr_unid_proced, o mesmo de 2015 a 2025; o "
                    "requisitante não tem quantidade: cada linha é 1 item). Vazio quando a view traz -1",
    "custo_impu_med_mat": "Custo imputado de medicamento e material em R$ (escala de jan/2015): preço público "
                          "(CMED/BPS) × quantidade da executante. Vazio nos outros tipos e sem preço público",
    "qtd_executante": "Medicamento e material: sim = a quantidade é a da executante; não = conta 1 unidade "
                      "(o item não ligou com a executante, ou é cobrado em fração)",
    "cid": "CID informado na linha (id_diag_cid), sem ponto",
    "competencia_mes": "Mês de faturamento (competência) da linha",

    # --- séries de custo
    "mes": "Mês do atendimento",
    "ano": "Ano do atendimento",
    "custo_oncologico": "Parte do custo que vem de procedimentos oncológicos, em R$",
    "n_procedimentos": "Nº de procedimentos (linhas) no período",
    "n_sem_valor": "Nº de procedimentos sem valor no período (não entram no custo)",
    "n_pacientes": "Nº de pacientes com algum procedimento no período",
    "cancer": "Tipo de câncer; \"3 cânceres\" = os 3 juntos, cada paciente uma vez só",

    # --- paciente
    "n_dias_com_procedimento": "Nº de dias diferentes com algum procedimento",
    "primeiro_procedimento": "Data do primeiro procedimento",
    "ultimo_procedimento": "Data do último procedimento",
    "custo_total": "Soma do custo conhecido (corrigido pela inflação) de todos os procedimentos, em R$",
    "primeiro_onco_data": "Data do primeiro procedimento oncológico",
    "primeiro_onco_evento": "Rótulo do primeiro procedimento oncológico",
}


def description(column):
    return DESCRIPTIONS.get(column) or clinical.description(column)


def columns(df, formats=None, **specific):
    """column_config com tooltip em toda coluna de `df` (ver clinical.interface.dictionary.columns)."""
    return clinical.columns(df, formats, **{**{c: DESCRIPTIONS[c] for c in df.columns if c in DESCRIPTIONS},
                                            **specific})
