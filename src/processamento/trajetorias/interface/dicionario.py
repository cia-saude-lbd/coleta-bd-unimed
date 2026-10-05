"""O que é cada coluna mostrada no app: vira a dica ao passar o mouse no cabeçalho.
Coluna sem descrição aqui recebe uma genérica pelo prefixo do nome (dat_, qtd_, ...)."""
import pandas as pd
import streamlit as st

DESCRICOES = {
    # --- eventos (view requisitante, padronizada)
    "data": "Data do atendimento (dat_atendimento)",
    "id_solic": "Número da guia/solicitação do atendimento; vazio quando a view traz -1",
    "cod_prod_med": "Código do procedimento ou item faturado",
    "procedimento": "Descrição do procedimento ou item faturado (dsc_prod_med)",
    "tipo": "Tipo do item: consulta, serviço complementar, honorário... (dsc_tipo_prod_med)",
    "especialidade": "Especialidade do médico que pediu o atendimento",
    "tipo_atendimento": "Ambulatorial, hospitalar ou pronto atendimento (dsc_tipo_atendimento)",
    "rotulo": "Categoria do evento pelas regras do processamento (ex.: tomografia, hemograma, "
              "consulta: cardiologia); sem regra = outros: <tipo>",
    "oncologico": "Marcado quando o procedimento ou a especialidade é oncológica "
                  "(quimioterapia, radioterapia, biópsia, anatomopatológico...)",
    "valor_unitario": "Valor unitário do item, em R$ (vlr_unid_proced); vazio quando não informado",
    "id_prestador": "Identificador do médico/prestador que pediu",
    "tipo_registro": "Código do tipo de registro (cod_tipo_registro)",
    "n_linhas": "Quantas linhas da view viraram este evento (repetições colapsadas em 1)",
    "competencia_mes": "Mês de faturamento (competência) em que o evento apareceu primeiro",
    "mes_relativo_sentinela": "Mês em relação ao sentinela: negativo = antes (-1 = 30 dias antes), "
                              "0 = do sentinela a 30 dias depois, positivo = depois",

    # --- paciente (tabela pacientes, aba Resumo)
    "id_pessoa": "Identificador do paciente: um por pessoa, mesmo com várias carteirinhas",
    "n_eventos": "Nº de eventos clínicos do paciente no período",
    "n_dias_com_evento": "Nº de dias diferentes com algum evento",
    "primeiro_evento": "Data do primeiro evento",
    "ultimo_evento": "Data do último evento",
    "valor_total": "Soma do valor unitário dos eventos, em R$",
    "primeiro_onco_data": "Data do primeiro evento oncológico",
    "primeiro_onco_evento": "Rótulo do primeiro evento oncológico",
    "sexo": "Sexo (cod_tipo_sexo da view pessoa)",
    "data_nascimento": "Data de nascimento",
    "titularidade": "TITULAR, DEPENDENTE ou os dois, quando a view pessoa traz ambos",
    "produto": "Tipo de produto/plano (cod_tipo_produto)",
    "data_inclusao": "Entrada no plano (vínculo mais recente)",
    "data_exclusao": "Saída do plano; vazio = ativo",
    "cliente_assistencial": "Indicador de cliente com cobertura assistencial",
    "cidade": "Cidade do endereço",
    "cod_municipio_ibge": "Código IBGE do município",
    "n_internacoes_drg": "Nº de internações com classificação DRG",
    "dias_internacao_total": "Soma dos dias de permanência real das internações DRG",
    "drg_mais_frequente": "Grupo DRG que mais aparece nas internações do paciente",
    "cancer_pulmao": "Algum DRG indica neoplasia respiratória (aproximação de câncer de pulmão)",
    "cancer_prostata": "Algum DRG indica neoplasia do aparelho reprodutor masculino "
                       "(aproximação de câncer de próstata)",
    "cancer_colorretal": "Algum DRG indica neoplasia digestiva (aproximação de câncer colorretal)",
    "cancer_drg": "Algum DRG de câncer (pulmão, próstata ou colorretal)",
    "tipo_cancer": "Tipo(s) de câncer indicados pelo DRG",
    "sentinela_data": "Data do sentinela: 1º evento oncológico de quem tem DRG de câncer",
    "sentinela_evento": "Rótulo do evento sentinela",
    "grupo": "cancer, cancer_sem_data, onco_sem_drg ou controle (ver aba Limpeza dos dados)",
    "idade_no_sentinela": "Idade, em anos completos, na data do sentinela (calculada pela data de nascimento)",
    "idade_atual": "Idade hoje, em anos completos, calculada pela data de nascimento (vale mesmo para "
                   "quem já saiu do plano; não sabemos se a pessoa está viva)",
    "n_comorbidades": "Nº de comorbidades registradas",
    "comorbidades": "Comorbidades registradas, separadas por ;",

    # --- view pessoa
    "seq_individuo": "Número da carteirinha (um por carteirinha)",
    "id_usr_contr": "Identificador do usuário no contrato (um por carteirinha)",
    "dat_inclusao_cliente": "Data de entrada no plano",
    "dat_exclusao_cliente": "Data de saída do plano; vazio = ativo",
    "ind_cliente_assistencial": "Indicador de cliente com cobertura assistencial",
    "cod_tipo_produto": "Tipo de produto/plano",
    "idade": "Idade que veio pronta na view pessoa: a idade em 22/06/2026 (dia da extração), para todos, "
             "inclusive quem saiu do plano anos antes. Não use; veja idade_no_sentinela e idade_atual na aba Resumo",
    "dat_nascimento": "Data de nascimento",
    "cod_tipo_sexo": "Sexo",
    "dsc_titularidade": "TITULAR ou DEPENDENTE no contrato",

    # --- view endereco
    "cod_tipo_endereco": "Código do tipo de endereço",
    "dsc_tipo_endereco": "Tipo de endereço (residencial, comercial...)",
    "num_grau_latitude": "Latitude do endereço",
    "num_grau_longitude": "Longitude do endereço",
    "dat_ini_vigencia": "Início da validade do endereço",
    "dat_fim_vigencia": "Fim da validade do endereço; vazio = vigente",
    "ind_endereco_ativo": "S = endereço ativo",
    "nom_cidade": "Cidade",
    "id_cidade": "Identificador da cidade",

    # --- view drg (classificação da internação, feita pela IAG)
    "id_procedimento_drg": "Identificador da internação classificada pelo DRG",
    "cod_drg_brasil": "Código do grupo DRG Brasil",
    "dsc_drg_brasil": "Grupo DRG Brasil: classifica a internação por diagnóstico e procedimento",
    "cod_drg_refinado": "Código do DRG refinado (com nível de complexidade)",
    "dsc_drg_refinado": "Descrição do DRG refinado",
    "qtd_dias_perman_prev_internac": "Permanência prevista pelo DRG Brasil, em dias (referência da internação)",
    "qtd_dias_perman_prev_alta": "Permanência prevista pelo DRG Brasil, em dias (referência da alta)",
    "qtd_dias_perman_prev_int_refin": "Permanência prevista pelo DRG refinado, em dias (referência da internação)",
    "qtd_dias_perman_prev_alt_refin": "Permanência prevista pelo DRG refinado, em dias (referência da alta)",
    "qtd_dias_permanencia_real": "Dias que o paciente de fato ficou internado",

    # --- view comorbidades (mistura comorbidades, origem RCS, e programas de cuidado, origem CUIDADO)
    "dsc_comorbidade": "Nome da comorbidade (só nas linhas de origem RCS; vazio nos programas de cuidado)",
    "dat_evento": "Data do evento clínico que registrou a comorbidade (só na origem RCS)",
    "dsc_classificacao": "Classificação do registro da comorbidade: OURO, PRATA ou BRONZE (origem RCS)",
    "dsc_origem": "RCS = comorbidade; CUIDADO = programa ou linha de cuidado em que o paciente está",
    "codigo": "Código do programa de cuidado (ex.: IDOSOS, HAS, DIABETES, ASMA, TEA; origem CUIDADO)",
    "atributos": "Detalhes do programa de cuidado, em JSON (ex.: ParticipaAD, DatAtendimento, Identificador)",
    "data_atualizacao": "Data em que o registro foi atualizado no sistema (não é data clínica)",
    "comorbidade": "Nome da comorbidade (dsc_comorbidade)",
    "classificacao": "Classificação do registro: OURO, PRATA ou BRONZE (significado a confirmar com a Unimed)",
    "programa": "Programa ou linha de cuidado (codigo); UNIMEDBH, AMPLA, UNIFACIL parecem produtos/planos",
    "cid": "CID informado no programa (Identificador ou COD_CID dos atributos), quando é um código CID",
    "lesao_orgao_alvo": "Programa registra lesão de órgão-alvo (ComLesao), ex.: hipertensão ou diabetes complicados",
    "categoria_lesao": "Onde é a lesão de órgão-alvo (Categoria): CARDIO, NEURO, FERIDA, MÚLTIPLA...",
    "data_lesao": "Data da lesão de órgão-alvo (DataLesao)",
    "atencao_domiciliar": "Participa de atenção domiciliar (ParticipaAD)",
    "outros": "Demais atributos do programa (sem o nº de processo judicial)",

    # --- Sankey
    "janela": "Período antes do sentinela (ex.: -3 a 0m = nos 3 meses antes)",
    "pacientes": "Nº de pacientes",
    "pct": "% de pacientes",
    "%": "% de pacientes",

    # --- Limpeza dos dados
    "etapa": "Etapa da limpeza, na ordem em que acontece",
    "motivo": "Por que as linhas saíram nesta etapa",
    "removidas": "Linhas removidas nesta etapa",
    "restantes": "Linhas que sobraram depois desta etapa",
    "% removidas": "Removidas nesta etapa, em % das linhas lidas",
    "critério": "Como o paciente entra no grupo",
    "view": "View de origem",
    "coluna": "Coluna da view",

    # --- aba Resumo
    "campo": "Coluna da tabela de pacientes",
    "valor": "Valor para este paciente",
    "descrição": "O que é o campo",
}

PREFIXOS = {
    "id_": "Identificador", "cod_": "Código", "dsc_": "Descrição", "nom_": "Nome",
    "dat_": "Data", "qtd_": "Quantidade", "vlr_": "Valor (R$)", "ind_": "Indicador",
    "num_": "Número", "flg_": "Indicador",
}

FORMATO_DATA = "DD/MM/YYYY"


def descricao(coluna):
    if coluna in DESCRICOES:
        return DESCRICOES[coluna]
    nome = str(coluna)
    for prefixo, tipo in PREFIXOS.items():
        if nome.startswith(prefixo):
            return f"{tipo}: {nome[len(prefixo):].replace('_', ' ')}"
    return None


def colunas(df, formatos=None, **especificas):
    """column_config com dica em toda coluna de `df`. `formatos`: {coluna: formato numérico}
    (ex.: "localized", "%.1f%%"); `especificas` troca a descrição de uma coluna nesta tabela."""
    formatos = formatos or {}
    cfg = {}
    for c in df.columns:
        dica = especificas.get(c) or descricao(c)
        if c in formatos:
            cfg[c] = st.column_config.NumberColumn(c, format=formatos[c], help=dica)
        elif pd.api.types.is_datetime64_any_dtype(df[c]):
            cfg[c] = st.column_config.DateColumn(c, format=FORMATO_DATA, help=dica)
        else:
            cfg[c] = st.column_config.Column(c, help=dica)
    return cfg
