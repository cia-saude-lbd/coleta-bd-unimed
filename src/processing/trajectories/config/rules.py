"""Regras de negócio dos dois processamentos (clinical e cost), num só lugar: rótulos dos itens, o que é
oncológico, como os 3 cânceres são identificados (DRG e CID), grupos de pacientes e quais tipos de item
cada processamento mantém. Os padrões são regex sobre texto em maiúsculas sem acento. Mudar qualquer
coisa aqui exige reprocessar (ver a CLI).

Os valores (regex, rótulos, nomes de grupo) são dados e ficam em português."""

# ---------------------------------------------------------------- rótulos dos itens (ambos)
# Consultas com estas especialidades recebem só o rótulo "consulta".
EMPTY_SPECIALTIES = ("GENERICA", "NAO INFORMADO", "NAO SE APLICA", "")

# Item que nenhuma regra classifica: "outros: <tipo>", menos o honorário, que sem regra é quase
# sempre cirurgia ou procedimento médico (prostatectomia, linfadenectomia, colectomia, hemodiálise...)
# e é a maior parte do custo que ficava em "outros".
UNMATCHED_BY_TYPE = {"HONORARIO": "cirurgia e procedimentos"}

# Rótulo = primeira regra que casa (a ordem importa); nenhuma regra -> UNMATCHED_BY_TYPE ou "outros: <tipo>".
PROCEDURE_GROUPS = [
    # antibiograma cita "quimioterápicos" (antimicrobianos): tem de vir antes da oncologia
    (r"ANTIBIOGRAMA", "cultura"),
    # oncologia antes das regras genéricas
    (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA", "quimioterapia"),
    (r"RADIOTERAP|BRAQUITERAP|ACELERADOR LINEAR|RADIOCIRURGIA", "radioterapia"),
    # a base escreve "IMUNOISTOQUIMICA" (sem H); peça cirúrgica e linfonodos também são anatomopatológico
    (r"ANATOMO.?PATOLOG|IMUNO.?H?ISTOQUIM|CITOPATOLOG|PECA (ANATOMICA|CIRURGICA)|GRUPOS DE LINFONODOS"
     r"|^COLORACAO ESPECIAL", "anatomopatologico"),
    # antes de tomografia e tireoide: "CINTILOGRAFIA DA TIREOIDE ... 99M TC" casaria com as duas
    (r"CINTILOGRAFIA|\bPET\b|PET.?CT|MEDICINA NUCLEAR", "medicina nuclear"),
    # exame endoscópico antes da biópsia: o procedimento diz mais; a biópsia fica em `oncologico`
    (r"COLONOSCOPIA|RETOSSIGMOIDOSCOPIA|POLIPECTOMIA DE COLON", "colonoscopia"),
    (r"BRONCOSCOPIA", "broncoscopia"),
    (r"ENDOSCOPIA|POLIPECTOMIA D[OA] (ESOFAGO|ESTOMAGO|DUODENO)", "endoscopia"),
    (r"BIOPSIA", "biopsia"),
    (r"ANTIGENO PROSTATICO|\bPSA\b", "psa"),
    (r"\bCEA\b|ANTIGENO CARCINOEMBRIONARIO|\bCA ?125\b|\bCA ?19.?9\b|ALFA.?FETOPROTEINA", "marcador tumoral"),
    # consulta / internação / urgência
    (r"^CONSULTA|CONSULTA EM CONSULTORIO", "consulta"),
    # "DIARIA" sozinho casava "VIDA DIARIA" (fisioterapia) e "CURVA TENSIONAL DIARIA"
    (r"VISITA HOSPITALAR|INTENSIVISTA|\bUTI\b|CLINICA DIARIA|^DIARIA\b", "internacao"),
    (r"URGENCIA|EMERGENCIA|PRONTO.?SOCORRO", "urgencia"),
    # exames de imagem e funcionais
    (r"MAMOGRAFIA", "mamografia"),
    (r"TOMOGRAFIA|\bTC\b", "tomografia"),
    (r"RESSONANCIA|\bRM\b", "ressonancia"),
    # a base abrevia como "US ABDOME TOTAL", "US MAMAS"...; antes de tireoide e urina ("US ... TIREOIDE")
    (r"ULTRA.?SSON|ULTRASSONOGRAFIA|ECOGRAFIA|DOPPLER|^US\b", "ultrassom"),
    (r"ECOCARDIOGRAMA", "ecocardiograma"),
    (r"\bECG\b|ELETROCARDIOGRAMA|HOLTER|ERGOMETRIC", "exame cardiaco"),
    (r"\bRX\b|RADIOGRAFIA|RAIO.?X", "raio-x"),
    (r"ESPIROMETRIA|PROVA DE FUNCAO PULMONAR", "funcao pulmonar"),
    # laboratório
    (r"HEMOGRAMA", "hemograma"),
    (r"GLICOSE|GLICEMIA|HEMOGLOBINA GLICADA|\bHBA1C\b", "glicemia"),
    (r"COLESTEROL|TRIGLICERID|\bHDL\b|\bLDL\b", "perfil lipidico"),
    (r"CREATININA|UREIA|CLEARANCE", "funcao renal"),
    (r"TRANSAMINASE|GAMA.?GLUTAMIL|BILIRRUBINA|FOSFATASE ALCALINA", "funcao hepatica"),
    (r"TIREO|\bTSH\b|\bT4\b|\bT3\b", "tireoide"),
    (r"SODIO|POTASSIO|MAGNESIO|CALCIO|FOSFORO", "eletrolitos"),
    (r"PROTEINA C REATIVA|HEMOSSEDIMENTACAO|\bVHS\b", "inflamacao"),
    (r"HEMOTERAPIC|GRUPO SANGUINEO|ANTIERITROCITARI|TRANSFUS|HEMACIAS|PLAQUETAFERESE", "hemoterapia"),
    (r"TROMBOPLASTINA|PROTROMBINA|FIBRINOGENIO|\bINR\b|D.?DIMERO", "coagulacao"),
    (r"CULTURA|ANTIBIOGRAMA", "cultura"),
    (r"URINA", "urina"),
    (r"VITAMINA|FERRITINA|FERRO SERICO|ACIDO FOLICO", "vitaminas e ferro"),
    # terapias
    (r"FISIO", "fisioterapia"),
    (r"PSICOTERAP|PSICOLOG", "psicologia"),
]

# ---------------------------------------------------------------- categorias dos rótulos (ambos + impact)
# Os "grupos de grupos" da tarefa 2 (coluna `categoria` dos eventos, dos procedimentos e da tabela de
# procedimentos do impact): cada rótulo cai em uma das
# 10 categorias. Um nome da lista vale para o rótulo igual e para os que começam com "<nome>:", e o
# rótulo igual vence o prefixo. Então "consulta" pega "consulta: oncologia"; "outros: medicamento" e
# "outros: material" têm categoria própria; e "outros" pega o resto de "outros: <tipo>" (taxa, diária,
# gabarito, servico complementar...), que são serviços complementares. Rótulo sem categoria fica vazio.
# Fora da assinatura das regras: mudar aqui não exige --force, basta `main.py <processamento> categories`.
LABEL_CATEGORIES = {
    "consultas ambulatoriais": ["consulta", "fisioterapia", "psicologia", "urgencia"],
    "exames laboratoriais": ["anatomopatologico", "biopsia", "vitaminas e ferro", "eletrolitos", "tireoide",
                             "hemograma", "funcao hepatica", "psa", "marcador tumoral", "inflamacao",
                             "funcao renal", "hemoterapia", "perfil lipidico", "glicemia", "cultura", "urina",
                             "coagulacao"],
    "exames de imagem": ["tomografia", "ressonancia", "ultrassom", "colonoscopia", "endoscopia", "raio-x",
                         "mamografia", "broncoscopia"],
    "procedimentos oncologicos": ["radioterapia", "medicina nuclear", "quimioterapia"],
    "internacao": ["internacao"],
    "cirurgias": ["cirurgia e procedimentos"],
    "outros exames": ["exame cardiaco", "funcao pulmonar", "ecocardiograma"],
    "servicos complementares": ["outros"],
    "medicamentos": ["outros: medicamento"],
    "materiais": ["outros: material"],
}
# Cor de cada categoria nos apps (as cores que o usuário deu às categorias; só exibição, fora das regras).
CATEGORY_COLORS = {
    "consultas ambulatoriais": "#FF0000",        # vermelho
    "exames laboratoriais": "#00FF00",           # verde claro
    "exames de imagem": "#4A86E8",               # azul
    "procedimentos oncologicos": "#FF00FF",      # rosa
    "internacao": "#6AA84F",                     # verde escuro
    "cirurgias": "#FF9900",                      # laranja
    "outros exames": "#A61C00",                  # marrom
    "servicos complementares": "#000000",        # preto
    "medicamentos": "#9900FF",                   # roxo
    "materiais": "#999999",                      # cinza
}

# ---------------------------------------------------------------- itens oncológicos (ambos)
# QUANDO: o primeiro evento oncológico (procedimento ou especialidade) é a data sentinela.
ONCOLOGY_PATTERN = (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA|RADIOTERAP"
                    r"|BRAQUITERAP|ACELERADOR LINEAR|BIOPSIA|ANATOMO.?PATOLOG|IMUNO.?HISTOQUIM")
# Casam o padrão acima mas não são oncológicos: antibiograma ("quimioterápicos" =
# antimicrobianos) e endoscopia de rotina ("com ou sem biópsia", teste da urease/H. pylori).
ONCOLOGY_EXCLUDE = r"ANTIBIOGRAMA|COM OU SEM BIOPSIA|C OU SEM BIOPSIA|UREASE|HELICOBACTER"
ONCOLOGY_SPECIALTIES = r"ONCOLOG|CANCEROLOG|RADIOTERAP"

# ---------------------------------------------------------------- os 3 cânceres (ambos)
# QUEM: descrição do grupo DRG. O DRG agrupa por sistema do corpo, então é uma aproximação.
DRG_CANCERS = {
    "pulmao": [r"NEOPLASIA.*RESPIRAT", r"RESPIRAT.*NEOPLASIA"],
    "prostata": [r"NEOPLASIA.*REPRODUTIVO MASCULIN", r"REPRODUTIVO MASCULIN.*NEOPLASIA"],
    "colorretal": [r"NEOPLASIA.*DIGEST", r"DIGEST.*NEOPLASIA"],
}
# Ex.: "DOENCAS DO FIGADO EXCETO NEOPLASIA" não é câncer.
DRG_EXCLUDE = r"EXCETO|NAO ONCOLOG|NAO NEOPLAS|SEM NEOPLAS"

# QUEM, também por CID (id_diag_cid das views de utilização; cod_cid vem vazio). Sem o ponto:
# C34.9 -> C349. Câncer primário do órgão (C) + carcinoma in situ e comportamento incerto (D).
CID_CANCERS = {
    "pulmao": r"^(C34|D022|D381)",                      # C34; D02.2 in situ; D38.1 incerto
    "prostata": r"^(C61|D075|D400)",                    # C61; D07.5 in situ; D40.0 incerto
    "colorretal": r"^(C1[89]|C2[01]|D01[0-3]|D37[3-5])",  # C18-C21; D01.0-D01.3; D37.3-D37.5
}
# Qualquer outro CID de neoplasia (capítulo C e D00-D48), metástase incluída (C77-C79): não é um
# dos 3 cânceres, só marca que o paciente tem "outro câncer".
CID_ANY_CANCER = r"^(C\d|D[0-4]\d)"
# Views de utilização onde se busca o CID (ambas: requisitante tem ~19% de CID, executante ~41%).
CID_VIEWS = ("requisitante", "executante")

# Grupos de pacientes (a mesma definição nos dois processamentos). A ordem é a de exibição em
# todo lugar: cancer_com_sentinela primeiro, sem_sinal_cancer por último.
GROUPS = {
    "cancer_com_sentinela": "DRG ou CID de câncer (pulmão, próstata ou colorretal), com data de sentinela",
    "cancer_sem_sentinela": "DRG de câncer, mas sem CID de câncer nem evento oncológico: não há data de sentinela "
                            "(os eventos e o custo do paciente existem normalmente)",
    "onco_sem_diagnostico": "evento oncológico, mas sem diagnóstico (DRG ou CID) de pulmão, próstata ou colorretal",
    "sem_sinal_cancer": "nenhum sinal de câncer de pulmão, próstata ou colorretal: sem DRG, sem CID e "
                        "sem evento oncológico",
}


def in_group_order(groups):
    """Nomes de grupo (ou um dict {grupo: n}) na ordem de GROUPS; grupos desconhecidos vão para o fim."""
    rank = {g: i for i, g in enumerate(GROUPS)}
    names = sorted(groups, key=lambda g: (rank.get(g, len(rank)), str(g)))
    return {g: groups[g] for g in names} if isinstance(groups, dict) else names

# ---------------------------------------------------------------- tipos de item por processamento
# Clinical (requisitante -> eventos): tipos de item que viram eventos. Material, medicamento, taxa
# e diária ficam de fora, a menos que sejam oncológicos.
CLINICAL_ITEM_TYPES = ("CONSULTA", "SERVICO COMPLEMENTAR", "HONORARIO")

# Cost (requisitante -> procedimentos): vazio = TODOS os itens (material, medicamento, taxa, diária...).
# Atenção: nas views, vlr_unid_proced é -1 (sem valor) em 100% de material, medicamento, taxa,
# diária e gabarito; só consulta, serviço complementar e honorário têm valor. Nesses itens o custo
# fica vazio (nunca -1, que daria custo negativo).
COST_ITEM_TYPES = ()

# ---------------------------------------------------------------- inflação (só cost)
# O preço da view é de tabela, o mesmo de 2015 a 2025: não cresce com a inflação. O `custo` de cada
# procedimento (e tudo o que sai dele: pacientes, séries, impacto) é o corrigido: custo_tabela × fator do
# mês, com fator = índice do mês ÷ índice do mês-base; o preço da view fica em `custo_tabela`.
# O índice mensal (IBGE) fica em config/ipca_mensal.csv; a conta, em domains/cost/build/inflation.py.
# Fora da assinatura das regras: mudar aqui não exige --force, basta `main.py cost inflation`.
INFLATION_INDEX = "ipca"              # uma coluna de ipca_mensal.csv (ipca = o índice geral); None = sem correção
# O mês a que o preço de tabela se refere (fator 1): jan/2015, o 1º mês dos dados. Segundo a Unimed, a
# tabela não foi corrigida, mas o pagamento foi: o custo corrigido cresce a partir do preço de tabela.
INFLATION_BASE_MONTH = "2015-01"

# ---------------------------------------------------------------- impacto dos prestadores (PP2)
# Impact (procedimentos do custo -> prestador x procedimento x mês/ano). Internação = os itens com
# um destes locais de atendimento (dsc_tipo_local_atend); datas próximas do mesmo paciente são a
# mesma internação. Fora: hospital-dia (só o dia) e internação domiciliar (custo ~0).
HOSPITALIZATION_LOCATIONS = ("INTERNACAO EM HOSPITAL",)
# Até N dias sem nenhum item entre duas datas continua a mesma internação (as datas são de cobrança:
# um dia sem item não quer dizer alta). No bucket real, 1 a 3 dias dão quase as mesmas internações.
HOSPITALIZATION_GAP_DAYS = 1
# Janela a partir da 1ª internação (sentinela de internação): o custo de cada prestador nos N meses depois
# dela. Só entra o paciente com a janela inteira nos dados (1ª internação até N meses antes do fim).
HOSPITALIZATION_WINDOW_MONTHS = 12

# ---------------------------------------------------------------- placeholders
# Valores de preenchimento tratados como nulo.
NULL_TEXTS = ("NAO INFORMADO", "NAO SE APLICA", "NAO IDENTIFICADO", "NI", "NA")
NULL_DATE_PREFIXES = ("1900-01-01", "9999-12-31")
