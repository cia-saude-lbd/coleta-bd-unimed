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
                          "(CMED/BPS) × qtd_impu_med_mat. Vazio nos outros tipos e sem preço público",
    "qtd_impu_med_mat": "Medicamento e material: a quantidade usada no custo imputado. A da executante (dividida "
                        "entre as linhas do mesmo item) ou 1, quando não veio da executante",
    "qtd_veio_da_executante": "Medicamento e material: True = qtd_impu_med_mat é a quantidade da executante; False = "
                              "o padrão, 1 (o item não ligou com a executante, ou é cobrado em fração)",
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

    # --- imputação de medicamento e material (aba Medicamentos e materiais)
    "linhas": "Nº de linhas (itens) de medicamento e material sem valor na view requisitante",
    "linhas_com_custo_imputado": "Linhas que ganharam custo imputado (o código tem preço público)",
    "pct_com_custo_imputado": "% das linhas que ganharam custo imputado",
    "linhas_qtd_executante": "Linhas com a quantidade da executante (qtd_veio_da_executante = True); as demais contam 1 "
                             "unidade (sem ligação ou cobradas em fração)",
    "pct_qtd_executante": "% das linhas com a quantidade da executante",
    "custo_impu_tabela": "Soma do custo imputado na escala de jan/2015 (preço de tabela × quantidade)",
    "custo_impu_corrigido": "Soma do custo imputado corrigido pela inflação do mês: é o que entrou no custo",
    "custo_por_linha": "Custo imputado corrigido ÷ linhas com custo imputado",
    "qtd": "Soma da quantidade da executante (qtd_producao_item, estorno com o sinal)",
    "itens": "Nº de itens (solicitação + código) da executante",
    "linhas_com_preco": "Linhas cujo código tem preço público",
    "custo_tabela_que_teria": "Quanto custariam na escala de jan/2015 (preço de tabela × quantidade): NÃO entram "
                              "no custo",
    "custo_corrigido_que_teria": "Quanto custariam corrigido pela inflação do mês: NÃO entram no custo",
    "conteudo": "O que permite cobrar o item em fração, pela descrição: UI, volume (mL), peso (g) ou \"CADA <unidade>\"",
    "n_linhas": "Linhas da executante com quantidade > 0 do código",
    "pct_linhas_qtd_alta": "% dessas linhas com quantidade >= 5 (o sinal de que é cobrado em fração)",
    "n_itens": "Nº de linhas do código nos procedimentos (requisitante)",
    "fonte": "De onde veio o preço: cmed_registro (TUSS 20 -> registro na Anvisa -> CMED), cmed_nome (substância + "
             "dose + via na CMED), bps (compra pública parecida no Banco de Preços em Saúde); vazio = sem preço",
    "referencia": "O item da fonte usado (apresentação da CMED ou descrição do CATMAT no BPS)",
    "n_candidatos": "Nº de itens da fonte que entraram na mediana do preço",
    "medida": "A unidade do preço, como a Unimed descreve o item (1 UNIDADE, 1 MILILITRO...)",
    "preco_unitario": "Preço de 1 unidade da medida na fonte (CMED: PF, preço fábrica, jun/2025), em R$",
    "preco_min": "Menor preço entre os candidatos, em R$",
    "preco_max": "Maior preço entre os candidatos, em R$",
    "mes_preco": "Mês do preço da fonte",
    "preco_tabela": "Preço levado a jan/2015 (÷ fator do IPCA), na escala do custo_tabela: é o que multiplica a "
                    "quantidade",
    "pontuacao": "Semelhança entre a descrição da Unimed e a da fonte (0 a 1)",
    "motivo_sem_preco": "Por que o código ficou sem preço",
    "n_codigos": "Nº de códigos",
    "pct_itens_do_tipo": "% das linhas do tipo (medicamento ou material)",
}


def description(column):
    return DESCRIPTIONS.get(column) or clinical.description(column)


def columns(df, formats=None, **specific):
    """column_config com tooltip em toda coluna de `df` (ver clinical.interface.dictionary.columns)."""
    return clinical.columns(df, formats, **{**{c: DESCRIPTIONS[c] for c in df.columns if c in DESCRIPTIONS},
                                            **specific})
