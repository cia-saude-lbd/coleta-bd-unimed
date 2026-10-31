"""Regras de negócio editáveis. Padrões são regex sobre texto maiúsculo e sem acento.
Mudar algo aqui exige reprocessar com --forcar."""

# Tipos de item que viram evento. Material, medicamento, taxa e diária ficam de fora,
# exceto se forem oncológicos.
TIPOS_EVENTO = ("CONSULTA", "SERVICO COMPLEMENTAR", "HONORARIO")

# Consultas com estas especialidades viram só "consulta".
ESPECIALIDADES_VAZIAS = ("GENERICA", "NAO INFORMADO", "NAO SE APLICA", "")

# Rótulo = 1ª regra que casar (a ordem importa); sem regra -> "outros: <tipo>".
GRUPOS_PROCEDIMENTO = [
    # antibiograma cita "quimioterápicos" (antimicrobianos): tem de vir antes da oncologia
    (r"ANTIBIOGRAMA", "cultura"),
    # oncologia antes das regras genéricas
    (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA", "quimioterapia"),
    (r"RADIOTERAP|BRAQUITERAP|ACELERADOR LINEAR|RADIOCIRURGIA", "radioterapia"),
    (r"ANATOMO.?PATOLOG|IMUNO.?HISTOQUIM|CITOPATOLOG", "anatomopatologico"),
    # exame endoscópico antes de biópsia: o procedimento diz mais; a biópsia fica em `oncologico`
    (r"COLONOSCOPIA|RETOSSIGMOIDOSCOPIA", "colonoscopia"),
    (r"BRONCOSCOPIA", "broncoscopia"),
    (r"ENDOSCOPIA", "endoscopia"),
    (r"BIOPSIA", "biopsia"),
    (r"ANTIGENO PROSTATICO|\bPSA\b", "psa"),
    (r"\bCEA\b|ANTIGENO CARCINOEMBRIONARIO|\bCA ?125\b|\bCA ?19.?9\b|ALFA.?FETOPROTEINA", "marcador tumoral"),
    # consulta / internação / urgência
    (r"^CONSULTA|CONSULTA EM CONSULTORIO", "consulta"),
    # "DIARIA" sozinho pegava "VIDA DIARIA" (fisioterapia) e "CURVA TENSIONAL DIARIA"
    (r"VISITA HOSPITALAR|INTENSIVISTA|\bUTI\b|CLINICA DIARIA|^DIARIA\b", "internacao"),
    (r"URGENCIA|EMERGENCIA|PRONTO.?SOCORRO", "urgencia"),
    # imagem e exames funcionais
    (r"MAMOGRAFIA", "mamografia"),
    (r"TOMOGRAFIA|\bTC\b", "tomografia"),
    (r"RESSONANCIA|\bRM\b", "ressonancia"),
    (r"ULTRA.?SSON|ULTRASSONOGRAFIA|ECOGRAFIA|DOPPLER", "ultrassom"),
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

# QUANDO: o 1º evento oncológico (procedimento ou especialidade) é a data do sentinela.
PADRAO_ONCOLOGICO = (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA|RADIOTERAP"
                     r"|BRAQUITERAP|ACELERADOR LINEAR|BIOPSIA|ANATOMO.?PATOLOG|IMUNO.?HISTOQUIM")
# Casam o padrão acima mas não são oncológicos: antibiograma ("quimioterápicos" =
# antimicrobianos) e endoscopia de rotina ("com ou sem biópsia", teste de urease/H. pylori).
EXCLUIR_ONCOLOGICO = r"ANTIBIOGRAMA|COM OU SEM BIOPSIA|C OU SEM BIOPSIA|UREASE|HELICOBACTER"
ESPECIALIDADES_ONCOLOGICAS = r"ONCOLOG|CANCEROLOG|RADIOTERAP"

# QUEM: descrição do grupo DRG. DRG agrupa por sistema, então é aproximação.
CANCERES_DRG = {
    "pulmao": [r"NEOPLASIA.*RESPIRAT", r"RESPIRAT.*NEOPLASIA"],
    "prostata": [r"NEOPLASIA.*REPRODUTIVO MASCULIN", r"REPRODUTIVO MASCULIN.*NEOPLASIA"],
    "colorretal": [r"NEOPLASIA.*DIGEST", r"DIGEST.*NEOPLASIA"],
}
# Ex.: "DOENCAS DO FIGADO EXCETO NEOPLASIA" não é câncer.
EXCLUIR_DRG = r"EXCETO|NAO ONCOLOG|NAO NEOPLAS|SEM NEOPLAS"

# Valores de preenchimento tratados como nulo.
SENT_TEXTO = ("NAO INFORMADO", "NAO SE APLICA", "NAO IDENTIFICADO", "NI", "NA")
SENT_DATA_PREFIXOS = ("1900-01-01", "9999-12-31")
