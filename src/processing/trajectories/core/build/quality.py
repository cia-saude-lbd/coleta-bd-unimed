"""Data hygiene (placeholders -> null, columns without information) and the report of what was
dropped. Counter names are saved in qualidade.json and stay in Portuguese."""
import json
import unicodedata

import pandas as pd

from trajectories.config import rules


def norm_text(series):
    """Upper case, no accents, no surrounding spaces."""
    s = pd.Series(series).astype("string").fillna("").str.strip().str.upper()
    return s.map(lambda x: "".join(ch for ch in unicodedata.normalize("NFD", x)
                                   if unicodedata.category(ch) != "Mn"))


def ints(series):
    """Keys sometimes come as float/str (e.g. endereco.id_pessoa)."""
    return pd.to_numeric(series, errors="coerce").astype("Int64")


def is_text(series):
    return not (pd.api.types.is_numeric_dtype(series)
                or pd.api.types.is_datetime64_any_dtype(series)
                or pd.api.types.is_bool_dtype(series))


def clear_placeholders(df, minus_one_numeric=()):
    """Text/date placeholders -> NA; -1 -> NA only in the given columns (never in keys)."""
    out = df.copy()
    nulls = set(rules.NULL_TEXTS)
    for c in out.columns:
        if is_text(out[c]):
            t = out[c].astype("string").str.strip()
            mask = t.str.upper().isin(nulls) | t.eq("") | t.str.startswith(rules.NULL_DATE_PREFIXES)
            out[c] = t.mask(mask)
    for c in minus_one_numeric:
        if c in out.columns:
            out[c] = out[c].mask(out[c] == -1)
    return out


def useless_columns(df, keep=()):
    """{column: reason} of the columns 100% null or constant."""
    out = {}
    for c in df.columns:
        if c in keep:
            continue
        n = df[c].nunique(dropna=True)
        if n == 0:
            out[c] = "100% nula/sentinela"
        elif n == 1 and len(df) > 1:
            out[c] = f"constante ({df[c].dropna().iloc[0]!r})"
    return out


class QualityReport:
    def __init__(self):
        self.counts = {}
        self.removed_columns = {}
        self.notes = {}

    def add(self, key, value):
        self.counts[key] = int(self.counts.get(key, 0) + int(value))

    def drop_columns(self, origin, df, keep=()):
        useless = useless_columns(df, keep)
        if useless:
            self.removed_columns.setdefault(origin, {}).update(useless)
        return df.drop(columns=list(useless))

    def to_dict(self):
        return {"contagens": dict(sorted(self.counts.items())),
                "colunas_removidas": self.removed_columns,
                "notas": self.notes}

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path):
        r = cls()
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        r.counts, r.removed_columns = d["contagens"], d["colunas_removidas"]
        r.notes = d.get("notas", {})
        return r
