"""Higiene dos dados (sentinelas -> nulo, colunas sem informação) e relatório do que
foi descartado."""
import json
import unicodedata

import pandas as pd

from ..config import regras


def norm_txt(serie):
    """Maiúsculo, sem acento e sem espaços nas pontas."""
    s = pd.Series(serie).astype("string").fillna("").str.strip().str.upper()
    return s.map(lambda x: "".join(ch for ch in unicodedata.normalize("NFD", x)
                                   if unicodedata.category(ch) != "Mn"))


def ints(serie):
    """Chaves às vezes vêm como float/str (ex.: endereco.id_pessoa)."""
    return pd.to_numeric(serie, errors="coerce").astype("Int64")


def eh_texto(serie):
    return not (pd.api.types.is_numeric_dtype(serie)
                or pd.api.types.is_datetime64_any_dtype(serie)
                or pd.api.types.is_bool_dtype(serie))


def limpar_sentinelas(df, numericas_menos_um=()):
    """Sentinelas de texto/data -> NA; -1 -> NA só nas colunas indicadas (nunca em chaves)."""
    out = df.copy()
    sent = set(regras.SENT_TEXTO)
    for c in out.columns:
        if eh_texto(out[c]):
            t = out[c].astype("string").str.strip()
            mask = t.str.upper().isin(sent) | t.eq("") | t.str.startswith(regras.SENT_DATA_PREFIXOS)
            out[c] = t.mask(mask)
    for c in numericas_menos_um:
        if c in out.columns:
            out[c] = out[c].mask(out[c] == -1)
    return out


def colunas_inuteis(df, manter=()):
    """{coluna: motivo} das colunas 100% nulas ou constantes."""
    out = {}
    for c in df.columns:
        if c in manter:
            continue
        n = df[c].nunique(dropna=True)
        if n == 0:
            out[c] = "100% nula/sentinela"
        elif n == 1 and len(df) > 1:
            out[c] = f"constante ({df[c].dropna().iloc[0]!r})"
    return out


class RelatorioQualidade:
    def __init__(self):
        self.contagens = {}
        self.colunas_removidas = {}
        self.notas = {}

    def somar(self, chave, valor):
        self.contagens[chave] = int(self.contagens.get(chave, 0) + int(valor))

    def remover_colunas(self, origem, df, manter=()):
        inuteis = colunas_inuteis(df, manter)
        if inuteis:
            self.colunas_removidas.setdefault(origem, {}).update(inuteis)
        return df.drop(columns=list(inuteis))

    def para_dict(self):
        return {"contagens": dict(sorted(self.contagens.items())),
                "colunas_removidas": self.colunas_removidas,
                "notas": self.notas}

    def salvar(self, caminho):
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(self.para_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def carregar(cls, caminho):
        r = cls()
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        r.contagens, r.colunas_removidas = d["contagens"], d["colunas_removidas"]
        r.notas = d.get("notas", {})
        return r
