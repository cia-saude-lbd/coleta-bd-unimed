"""Leitura das descrições de medicamentos e materiais, da Unimed e das fontes públicas: o texto vira
substância, dose, via, medida da unidade e tamanho da embalagem. Só funções puras, sem dados: quem liga
a descrição ao preço é matching.py."""
import re
import unicodedata

import numpy as np
import pandas as pd

DROPS_PER_ML = 20                  # 1 mL = 20 gotas (a conversão usual)


def normalize(text):
    """Maiúsculas, sem acento, decimal com ponto ("0,25" -> "0.25", "1.000 MG" -> "1000 MG"), sem espaço
    sobrando. "7 5X7 5CM" (a Unimed tira o ponto) fica como veio."""
    if text is None or (isinstance(text, float) and np.isnan(text)) or pd.isna(text):
        return ""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().upper()
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)            # milhar da CMED: 1.000 MG
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)                 # decimal: 0,25
    t = re.sub(r"[^A-Z0-9.%/+()\-;, ]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


MASS = {"MCG": 0.001, "MG": 1.0, "G": 1000.0}
DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(MCG|MG|G|UI|U|MEQ|%|KCAL)\b(?:\s*/\s*(\d+(?:\.\d+)?)?\s*(ML|G|L|DOSE|GOTA|H)\b)?")
VOLUME_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ML|L)\b")


def _num(x):
    return f"{float(x):g}"


def doses(text):
    """As doses da descrição, comparáveis: "500MG/ML", "1G" -> "1000MG", "0.4MG/ML". Massa sempre em mg."""
    out = set()
    for value, unit, per_value, per_unit in DOSE_RE.findall(text):
        v = float(value)
        if unit in MASS:
            v, unit = v * MASS[unit], "MG"
        dose = f"{_num(v)}{unit}"
        if per_unit:
            per = float(per_value) if per_value else 1.0
            if per != 1.0 and per_unit in ("ML", "G"):     # 250MG/5ML -> 50MG/ML
                dose = f"{_num(v / per)}{unit}/{per_unit}"
            else:
                dose = f"{dose}/{per_unit}"
        out.add(dose)
    return out


# Forma -> via. Só compara a via quando as duas descrições têm uma.
ROUTES = {
    "oral_solido": r"\b(COMP|COM|CP|CPR|CAPS|CAP|DRG|DRAG|COMPRIMIDOS?|CAPSULAS?|PAST|GRAN)\b",
    "injetavel": r"\b(INJ|INJETAVEL|AMP|FA|PO LIOF|LIOF|BOLS|BOLSA|INFUS|IV|IM|SC)\b",
    "oral_liquido": r"\b(SOL OR|SUSP OR|XPE|XAROPE|GTS|GOTAS|ELIX|EMU OR|SOL ORAL|SUSP ORAL)\b",
    "topico": r"\b(POM|CREM|CREME|GEL|LOC|TOPICO|DERM|PASTA|UNG)\b",
    "nasal_inalatorio": r"\b(NASAL|AER|AEROSOL|INAL|SPRAY|NEB)\b",
    "oftalmico": r"\b(COL|OFT|OFTALMICO|OFTALMICA)\b",
    "retal_vaginal": r"\b(SUP|SUPOS|VAG|VAGINAL|RETAL|ENEMA)\b",
}


def route(text):
    for name, pattern in ROUTES.items():
        if re.search(pattern, text):
            return name
    if re.search(r"\bVO\b", text):              # "VO FR ( CADA 1 GOTA )", "VO ENV": líquido; "VO COMP" já saiu
        return "oral_liquido" if re.search(r"\b(FR|ENV|SACHE|GOTAS?|ML|MILILITROS?)\b", text) else "oral_solido"
    return None


# Palavras que não fazem parte do nome da substância: sais, hidratos e formas.
SALT_PREFIXES = ("CLORIDRATO", "DICLORIDRATO", "BROMIDRATO", "MALEATO", "SULFATO", "ACETATO", "CITRATO",
                 "FUMARATO", "SUCCINATO", "TARTARATO", "HEMITARTARATO", "BESILATO", "MESILATO", "FOSFATO",
                 "CLORETO", "CARBONATO", "BICARBONATO", "GLUCONATO", "LACTATO", "NITRATO", "OXALATO",
                 "PROPIONATO", "DIPROPIONATO", "VALERATO", "ESTOLATO", "ESTEARATO", "PAMOATO", "TOSILATO",
                 "BITARTARATO", "CLORIDRATO DE", "DIIDROCLORIDRATO", "HICLATO", "XINAFOATO", "IODETO",
                 "BROMETO", "HIDROXIDO", "OXIDO", "SAL", "ESILATO", "MALATO", "DECANOATO", "ENANTATO")
SALT_WORDS = {"SODICA", "SODICO", "POTASSICA", "POTASSICO", "CALCICA", "CALCICO", "MAGNESICA", "MONOIDRATADA",
              "MONOIDRATADO", "DI", "HIDRATADA", "HIDRATADO", "DIIDRATADA", "DIIDRATADO", "TRIIDRATADA",
              "TRIIDRATADO", "TETRAIDRATADO", "HEPTAIDRATADO", "HEXAIDRATADO", "PENTAIDRATADO",
              "ANIDRA", "ANIDRO", "BASE", "DE", "DA", "DO", "E", "SESQUI", "HIDRATO", "BENZATINA",
              "TRIHIDRATADO", "MONOHIDRATADO", "MONOHIDRATADA", "DISSODICO", "DISSODICA", "ZINCICA",
              "MONO", "TRI", "TETRA", "PENTA", "HEXA", "HEPTA", "HEMI"}
MINERALS = {"SODIO", "POTASSIO", "MAGNESIO", "CALCIO", "ZINCO", "FERRO", "FERROSO", "AMONIO", "LITIO",
            "ALUMINIO", "COBRE", "SELENIO", "MANGANES", "CROMO", "BARIO", "PRATA"}
FORM_WORDS = {"SOL", "INJ", "AMP", "FA", "FR", "VO", "COMP", "CAPS", "CAP", "COM", "SUSP", "OR", "XPE",
              "BOLS", "SER", "ENV", "TOPICO", "NASAL", "GOTAS", "GTS", "CREM", "POM", "GEL", "PO", "LIOF",
              "MANIPULADO", "EMB", "HOSP", "INFUS", "IV", "IM", "SC", "AER", "COL", "OFT"}


def _component_key(name):
    """Uma substância -> o seu núcleo. "MALEATO DE ENALAPRIL" -> "ENALAPRIL"; "HEMIFUMARATO DE QUETIAPINA"
    -> "QUETIAPINA" (todo "<...ATO/ETO/ITO> DE" no início é sal); "DIPIRONA SODICA" -> "DIPIRONA";
    "CLORETO DE SODIO" fica "CLORETO SODIO" (sem o sal, sobraria só o mineral). A Unimed e a CMED passam
    pela mesma regra, então as duas chegam à mesma chave."""
    words = [w for w in re.split(r"[\s\-()]+", name) if w]
    core = [w for w in words if w not in SALT_WORDS]
    salt = bool(core) and (core[0] in SALT_PREFIXES
                           or (core[0].endswith(("ATO", "ETO", "ITO")) and len(words) > 1 and words[1] == "DE"))
    if salt:
        rest = core[1:]
        if rest and not set(rest) <= MINERALS:
            core = rest
    return " ".join(w for w in core if not w.isdigit())


# Nomes da Unimed que a CMED escreve de outro jeito (só os sem ambiguidade; classes como "INIBIDOR DE BOMBA
# DE PROTON" ficam sem preço: a escolha da substância é de quem usa).
SYNONYMS = {"AGUA BIDESTILADA": "AGUA PARA INJECAO", "AGUA DESTILADA": "AGUA PARA INJECAO"}


def substance_key(text):
    """A chave da substância (ou da associação), comparável entre a Unimed e a CMED: os núcleos em ordem.
    As partes vêm separadas por "+" (Unimed) ou ";" e "," (CMED)."""
    text = SYNONYMS.get(str(text).strip(), str(text))
    parts = [p.strip() for p in re.split(r"[;+,]", text) if p.strip()]
    keys = sorted({_component_key(p) for p in parts} - {""})
    return " + ".join(keys)


def description_substance(text):
    """O nome no início da descrição da Unimed, até o 1º número ou a 1ª palavra de forma."""
    words = []
    for w in text.replace("(", " ( ").split():
        if re.match(r"^\d", w) or w in FORM_WORDS or w == "(":
            break
        words.append(w)
    return " ".join(words)


def unit_measure(text):
    """A unidade em que a Unimed conta o item: ("ML", 10) em "(CADA 10 MILILITRO)", ("UNIDADE", 2) em
    "(CADA 2 UNIDADES)", ("UNIDADE", 10) em "(PACOTE COM 10 UNIDADES)", ("GOTA", 1), ("G", 1); senão
    ("UNIDADE", 1): 1 ampola, 1 comprimido, 1 frasco..."""
    if re.search(r"METRO QUADRADO|\bM2\b", text):
        return "M2", 1.0
    m = re.search(r"CADA\s+(\d+(?:\.\d+)?)\s*(MILILITROS?|ML|GRAMAS?|GOTAS?|UNIDADES? INTERNACIONA\w*|UNIDADES?|UN)\b", text)
    if m is None:
        m = re.search(r"(?:PACOTE|CAIXA|CX|PCT)\s+(?:COM\s+)?(\d+)\s*(UNIDADES?|UN)\b", text)
    if m is None:
        return "UNIDADE", 1.0
    amount, unit = float(m.group(1)), m.group(2)
    if unit.startswith(("MILILITRO", "ML")):
        return "ML", amount
    if unit.startswith("GRAMA"):
        return "G", amount
    if unit.startswith("GOTA"):
        return "GOTA", amount
    if "INTERNACIONA" in unit:
        return "UI", amount
    return "UNIDADE", amount


# --- embalagem da CMED -----------------------------------------------------------------------------------

CONTAINERS = r"(AMP|AMPOLAS?|FA|FAS|FR|FRS|FRASCOS?|BOLS|BOLSAS?|SER|SERINGAS?|ENV|ENVELOPES?|BL|BLISTERS?|STRIP|SACHES?|CARP|TB|BG|BISNAGAS?|FLAC|CAN|CANETAS?|CART|FLA|SACH|POTE|CPR)"


def package(apresentacao):
    """Apresentação da CMED -> (nº de unidades, volume de cada uma em mL ou g, a medida do volume).
    "CT 120 AMP VD AMB X 2 ML" -> (120, 2, "ML"); "CT BL AL PLAS X 30" -> (30, None, None);
    "CT 2 BL AL PLAS X 15" -> (30, None, None); "CT FA + SER DESC" -> (1, None, None)."""
    t = normalize(apresentacao)
    volume, measure = None, None
    tail = re.findall(r"\bX\s+(\d+(?:\.\d+)?)\s*(ML|L|G|KG)?\b", t)
    count_tail = None
    if tail:
        value, unit = tail[-1]
        if unit:
            volume = float(value) * (1000 if unit in ("L", "KG") else 1)
            measure = "ML" if unit in ("ML", "L") else "G"
        else:
            count_tail = float(value)
    m = re.search(rf"\b(\d+)\s+{CONTAINERS}\b", t)
    count_box = float(m.group(1)) if m else None
    if count_box and count_tail:
        return count_box * count_tail, volume, measure
    return (count_box or count_tail or 1.0), volume, measure


def unit_price(pack_price, apresentacao, measure, amount, unimed_volume=None):
    """Preço de `amount` da medida da Unimed, a partir do preço da embalagem da CMED. None quando não dá
    para converter (ex.: a Unimed conta mL e a CMED não diz o volume)."""
    n, volume, vol_measure = package(apresentacao)
    if measure == "UNIDADE":
        if unimed_volume and volume and vol_measure == "ML" and abs(volume - unimed_volume) > 1e-6:
            return pack_price / (n * volume) * unimed_volume * amount     # o frasco da CMED é de outro volume
        return pack_price / n * amount
    if measure in ("ML", "GOTA", "G"):
        if not volume:
            return None
        if measure == "G" and vol_measure != "G":
            return None
        per = pack_price / (n * volume)
        return per * (amount / DROPS_PER_ML if measure == "GOTA" else amount)
    if measure == "UI":                          # 100 UI/ML x 10 mL por frasco -> o preço de 1 UI
        per_ml = [float(v) for v, per in re.findall(r"(\d+(?:\.\d+)?)\s*UI\s*/\s*(ML)\b", normalize(apresentacao))]
        if not per_ml or not volume or vol_measure != "ML":
            return None
        return pack_price / (n * volume * per_ml[0]) * amount
    return None


# --- ligação -----------------------------------------------------------------------------------------------

SPEC_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ML|MM|CM|M|L|G|FR|MCL|UI|MG|KG|POL)\b")


def numbers(text):
    """Os números do texto, comparáveis ("40.0" = "40"), sem o que está entre parênteses nem os códigos de
    catálogo (5 dígitos ou mais, ex.: "PLASTIPAK 990172")."""
    clean = re.sub(r"\(.*?\)", "", text)
    return {_num(n) for n in re.findall(r"\d+(?:\.\d+)?", clean) if len(n.split(".")[0]) < 5}


def specs(text):
    """Os números com unidade ("1ML", "20CM", "22G"): têm de aparecer iguais no CATMAT."""
    return {f"{_num(v)}{u}" for v, u in SPEC_RE.findall(re.sub(r"\(.*?\)", "", text))}


# Unidade de fornecimento do BPS -> quanto dela vale 1 da medida da Unimed (None = não converte)
BPS_PIECES = {"UNIDADE", "AMPOLA", "FRASCO", "FRASCO-AMPOLA", "SERINGA", "BOLSA", "COMPRIMIDO", "CAPSULA",
              "ENVELOPE", "ROLO", "BISNAGA", "DRAGEA", "TUBETE", "SACHE", "CARPULE", "TUBO", "BLISTER"}


def bps_factor(measure, amount, unit):
    """Quantas unidades do BPS há em `amount` da medida da Unimed."""
    unit = normalize(unit)
    if measure == "UNIDADE":
        if unit in BPS_PIECES:
            return amount
        if unit == "PAR":
            return amount / 2
        return None
    if measure in ("ML", "GOTA"):
        ml = amount / DROPS_PER_ML if measure == "GOTA" else amount
        return {"MILILITRO": ml, "LITRO": ml / 1000}.get(unit)
    if measure == "G":
        return {"GRAMA": amount, "QUILOGRAMA": amount / 1000}.get(unit)
    if measure == "M2":
        return amount if unit == "METRO QUADRADO" else None
    return None
