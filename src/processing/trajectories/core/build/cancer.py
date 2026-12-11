"""Quem tem câncer de pulmão, próstata ou colorretal, de qual tipo e desde quando. Duas fontes
(regras em config/rules.py), juntadas por paciente, sem contar ninguém duas vezes:
  DRG  descrição do grupo DRG de alguma internação (sem data)
  CID  id_diag_cid dos atendimentos (com data). Outros CIDs de neoplasia, metástase incluída,
       só marcam "outro câncer".
Sentinela = o que vier primeiro: 1º CID de câncer ou 1º evento oncológico."""
import re

import pandas as pd

from trajectories.core.build.quality import norm_text

OTHER = "outro"
CID_SENTINEL = "CID de câncer"      # sentinela_evento quando a data veio do CID


def norm_cid(series):
    """'c34.9 ' -> 'C349'; vazio e 'NI' -> nulo."""
    s = series.astype("string").str.upper().str.replace(r"[.\s]", "", regex=True)
    return s.where(~s.isin(["", "NI", "NA", "-1"]))


class DrgCancerClassifier:
    """Marca, em cada linha de DRG, quais cânceres a descrição casa (drg_<type>)."""

    def __init__(self, cfg):
        self.patterns = {c: [re.compile(p) for p in ps] for c, ps in cfg.drg_cancers.items()}
        self.exclude = re.compile(cfg.drg_exclude)

    @property
    def types(self):
        return list(self.patterns)

    def _flags(self, txt):
        if not txt or self.exclude.search(txt):
            return {c: False for c in self.patterns}
        return {c: any(p.search(txt) for p in ps) for c, ps in self.patterns.items()}

    def flag(self, drg, columns=("dsc_drg_brasil", "dsc_drg_refinado")):
        out = pd.DataFrame(False, index=drg.index, columns=[f"drg_{c}" for c in self.patterns])
        for col in columns:
            if col not in drg.columns:
                continue
            txt = norm_text(drg[col])
            lookup = {u: self._flags(u) for u in txt.unique()}
            for c in self.patterns:
                out[f"drg_{c}"] |= txt.map(lambda u: lookup[u][c]).astype(bool)
        return out


class CidCancerClassifier:
    """CID normalizado -> 'pulmao' | 'prostata' | 'colorretal' | 'outro' (outra neoplasia) | nulo."""

    def __init__(self, cfg):
        self.patterns = {c: re.compile(p) for c, p in cfg.cid_cancers.items()}
        self.any = re.compile(cfg.cid_any_cancer)

    @property
    def types(self):
        return list(self.patterns)

    def _type(self, cid):
        if not isinstance(cid, str):
            return None
        found = next((c for c, p in self.patterns.items() if p.match(cid)), None)
        return found or (OTHER if self.any.match(cid) else None)

    def type(self, cid):
        cid = norm_cid(cid)
        return cid.map({u: self._type(u) for u in cid.dropna().unique()}).astype("string")


class SentinelDetector:
    """Junta DRG (drg_<type>) e CID (cid_<type>_data) por paciente e define tipo, sentinela e grupo:
        cancer_com_sentinela  DRG ou CID de um dos 3 cânceres, com data de sentinela
        cancer_sem_sentinela  DRG de câncer, sem CID de câncer nem evento oncológico (sem data)
        onco_sem_diagnostico  evento oncológico, sem DRG nem CID dos 3 cânceres
        sem_sinal_cancer      nenhum sinal"""

    def __init__(self, types):
        self.types = list(types)

    def apply(self, pat):
        pat = pat.copy()
        drg, cid = {}, {}
        for t in self.types:
            d, c = f"drg_{t}", f"cid_{t}_data"
            pat[d] = pat[d].fillna(False).astype(bool) if d in pat else False
            pat[c] = pd.to_datetime(pat[c]) if c in pat else pd.NaT
            drg[t], cid[t] = pat[d], pat[c].notna()
            pat[f"cancer_{t}"] = drg[t] | cid[t]
        cols = [f"cancer_{t}" for t in self.types]
        pat["cancer_drg"] = pd.concat(drg, axis=1).any(axis=1)
        pat["cancer_cid"] = pd.concat(cid, axis=1).any(axis=1)
        pat["fonte_cancer"] = pd.Series(pd.NA, index=pat.index, dtype="string")
        pat.loc[pat["cancer_drg"], "fonte_cancer"] = "drg"
        pat.loc[pat["cancer_cid"], "fonte_cancer"] = "cid"
        pat.loc[pat["cancer_drg"] & pat["cancer_cid"], "fonte_cancer"] = "drg+cid"
        pat["tipo_cancer"] = pat[cols].apply(
            lambda r: "|".join(c.removeprefix("cancer_") for c in cols if r[c]), axis=1
        ).replace("", pd.NA).astype("string")
        cancer = pat[cols].any(axis=1)

        # sentinela: o que vier primeiro; empate fica com o evento oncológico (mais informativo)
        cid_date = pat[[f"cid_{t}_data" for t in self.types]].min(axis=1)
        onco = pd.to_datetime(pat["primeiro_onco_data"]) if "primeiro_onco_data" in pat else pd.NaT
        by_cid = cid_date.notna() & (onco.isna() | (cid_date < onco))
        pat["sentinela_data"] = onco.where(~by_cid, cid_date).where(cancer)
        pat["sentinela_origem"] = (pd.Series("evento oncológico", index=pat.index, dtype="string")
                                   .where(~by_cid, "CID").where(pat["sentinela_data"].notna()))
        event = pat["primeiro_onco_evento"] if "primeiro_onco_evento" in pat else pd.NA
        pat["sentinela_evento"] = (pd.Series(event, index=pat.index, dtype="string")
                                   .where(~by_cid, CID_SENTINEL).where(pat["sentinela_data"].notna()))

        has_onco = onco.notna() if isinstance(onco, pd.Series) else pd.Series(False, index=pat.index)
        pat["grupo"] = "sem_sinal_cancer"
        pat.loc[has_onco & ~cancer, "grupo"] = "onco_sem_diagnostico"
        pat.loc[cancer & pat["sentinela_data"].isna(), "grupo"] = "cancer_sem_sentinela"
        pat.loc[cancer & pat["sentinela_data"].notna(), "grupo"] = "cancer_com_sentinela"
        pat["grupo"] = pat["grupo"].astype("string")
        return pat
