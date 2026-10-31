"""Business rules of both processings (clinical and cost), in one place: item labels, what is
oncological, how the 3 cancers are identified (DRG and CID), patient groups, and which item types
each processing keeps. Patterns are regex over upper-case text without accents. Changing anything
here requires reprocessing (see the CLI).

The values (regex, labels, group names) are data and stay in Portuguese."""

# ---------------------------------------------------------------- item labels (both processings)
# Consultations with these specialties are labelled just "consulta".
EMPTY_SPECIALTIES = ("GENERICA", "NAO INFORMADO", "NAO SE APLICA", "")

# Label = first rule that matches (order matters); no rule -> "outros: <tipo>".
PROCEDURE_GROUPS = [
    # antibiogram mentions "quimioterápicos" (antimicrobials): must come before oncology
    (r"ANTIBIOGRAMA", "cultura"),
    # oncology before the generic rules
    (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA", "quimioterapia"),
    (r"RADIOTERAP|BRAQUITERAP|ACELERADOR LINEAR|RADIOCIRURGIA", "radioterapia"),
    (r"ANATOMO.?PATOLOG|IMUNO.?HISTOQUIM|CITOPATOLOG", "anatomopatologico"),
    # endoscopic exam before biopsy: the procedure says more; the biopsy stays in `oncologico`
    (r"COLONOSCOPIA|RETOSSIGMOIDOSCOPIA", "colonoscopia"),
    (r"BRONCOSCOPIA", "broncoscopia"),
    (r"ENDOSCOPIA", "endoscopia"),
    (r"BIOPSIA", "biopsia"),
    (r"ANTIGENO PROSTATICO|\bPSA\b", "psa"),
    (r"\bCEA\b|ANTIGENO CARCINOEMBRIONARIO|\bCA ?125\b|\bCA ?19.?9\b|ALFA.?FETOPROTEINA", "marcador tumoral"),
    # consultation / hospitalization / emergency
    (r"^CONSULTA|CONSULTA EM CONSULTORIO", "consulta"),
    # "DIARIA" alone matched "VIDA DIARIA" (physiotherapy) and "CURVA TENSIONAL DIARIA"
    (r"VISITA HOSPITALAR|INTENSIVISTA|\bUTI\b|CLINICA DIARIA|^DIARIA\b", "internacao"),
    (r"URGENCIA|EMERGENCIA|PRONTO.?SOCORRO", "urgencia"),
    # imaging and functional exams
    (r"MAMOGRAFIA", "mamografia"),
    (r"TOMOGRAFIA|\bTC\b", "tomografia"),
    (r"RESSONANCIA|\bRM\b", "ressonancia"),
    (r"ULTRA.?SSON|ULTRASSONOGRAFIA|ECOGRAFIA|DOPPLER", "ultrassom"),
    (r"ECOCARDIOGRAMA", "ecocardiograma"),
    (r"\bECG\b|ELETROCARDIOGRAMA|HOLTER|ERGOMETRIC", "exame cardiaco"),
    (r"\bRX\b|RADIOGRAFIA|RAIO.?X", "raio-x"),
    (r"ESPIROMETRIA|PROVA DE FUNCAO PULMONAR", "funcao pulmonar"),
    # laboratory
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
    # therapies
    (r"FISIO", "fisioterapia"),
    (r"PSICOTERAP|PSICOLOG", "psicologia"),
]

# ---------------------------------------------------------------- oncological items (both)
# WHEN: the first oncological event (procedure or specialty) is the sentinel date.
ONCOLOGY_PATTERN = (r"QUIMIOTERAP|ANTINEOPLAS|\bQT ORAL\b|TERAPIA ONCOLOGICA|RADIOTERAP"
                    r"|BRAQUITERAP|ACELERADOR LINEAR|BIOPSIA|ANATOMO.?PATOLOG|IMUNO.?HISTOQUIM")
# Match the pattern above but are not oncological: antibiogram ("quimioterápicos" =
# antimicrobials) and routine endoscopy ("com ou sem biópsia", urease test/H. pylori).
ONCOLOGY_EXCLUDE = r"ANTIBIOGRAMA|COM OU SEM BIOPSIA|C OU SEM BIOPSIA|UREASE|HELICOBACTER"
ONCOLOGY_SPECIALTIES = r"ONCOLOG|CANCEROLOG|RADIOTERAP"

# ---------------------------------------------------------------- the 3 cancers (both)
# WHO: description of the DRG group. DRG groups by body system, so this is an approximation.
DRG_CANCERS = {
    "pulmao": [r"NEOPLASIA.*RESPIRAT", r"RESPIRAT.*NEOPLASIA"],
    "prostata": [r"NEOPLASIA.*REPRODUTIVO MASCULIN", r"REPRODUTIVO MASCULIN.*NEOPLASIA"],
    "colorretal": [r"NEOPLASIA.*DIGEST", r"DIGEST.*NEOPLASIA"],
}
# E.g. "DOENCAS DO FIGADO EXCETO NEOPLASIA" is not cancer.
DRG_EXCLUDE = r"EXCETO|NAO ONCOLOG|NAO NEOPLAS|SEM NEOPLAS"

# WHO, also by CID (id_diag_cid of the utilization views; cod_cid is empty). Without the dot:
# C34.9 -> C349. Primary cancer of the organ (C) + carcinoma in situ and uncertain behavior (D).
CID_CANCERS = {
    "pulmao": r"^(C34|D022|D381)",                      # C34; D02.2 in situ; D38.1 uncertain
    "prostata": r"^(C61|D075|D400)",                    # C61; D07.5 in situ; D40.0 uncertain
    "colorretal": r"^(C1[89]|C2[01]|D01[0-3]|D37[3-5])",  # C18-C21; D01.0-D01.3; D37.3-D37.5
}
# Any other neoplasm CID (chapter C and D00-D48), metastasis included (C77-C79): not one of the
# 3 cancers, it only flags that the patient has "another cancer".
CID_ANY_CANCER = r"^(C\d|D[0-4]\d)"
# Utilization views searched for the CID (both: requisitante has ~19% CID, executante ~41%).
CID_VIEWS = ("requisitante", "executante")

# Patient groups (the same definition in both processings). The order is the display order
# everywhere: cancer first, controle last.
GROUPS = {
    "cancer": "DRG ou CID de câncer (pulmão, próstata ou colorretal) e data de sentinela",
    "cancer_sem_data": "DRG de câncer, sem evento oncológico nem CID (sem data)",
    "onco_sem_drg": "evento oncológico, sem DRG nem CID dos 3 cânceres",
    "controle": "nenhum sinal de câncer de pulmão, próstata ou colorretal",
}


def in_group_order(groups):
    """Group names (or a {group: n} dict) in the GROUPS order; unknown groups go at the end."""
    rank = {g: i for i, g in enumerate(GROUPS)}
    names = sorted(groups, key=lambda g: (rank.get(g, len(rank)), str(g)))
    return {g: groups[g] for g in names} if isinstance(groups, dict) else names

# ---------------------------------------------------------------- item types per processing
# Clinical (requisitante -> events): item types that become events. Material, medication, fee
# and daily rate stay out, unless they are oncological.
CLINICAL_ITEM_TYPES = ("CONSULTA", "SERVICO COMPLEMENTAR", "HONORARIO")

# Cost (requisitante -> procedures): empty = ALL items (material, medication, fee, daily rate...).
# Warning: in the views, vlr_unid_proced is -1 (no value) in 100% of material, medication, fee,
# daily rate and gabarito; only consultation, complementary service and fee have a value. For those
# items the cost stays empty (never -1, which would give a negative cost).
COST_ITEM_TYPES = ()

# ---------------------------------------------------------------- placeholders
# Filler values treated as null.
NULL_TEXTS = ("NAO INFORMADO", "NAO SE APLICA", "NAO IDENTIFICADO", "NI", "NA")
NULL_DATE_PREFIXES = ("1900-01-01", "9999-12-31")
