"""O que os dois processamentos fazem igual com as linhas das views de utilização (requisitante,
executante): limpeza básica e o rótulo do item. Todo descarte é contado no QualityReport
(qualidade.json)."""
import re

import pandas as pd

from trajectories.config import rules
from trajectories.core.build.quality import ints, norm_text


def column(df, name):
    return df[name] if name in df.columns else pd.Series(pd.NA, index=df.index, dtype="string")


class RowCleaner:
    """Linhas brutas de um mês -> (linhas, id_pessoa, data) válidas e dentro do período."""

    def __init__(self, cfg, report):
        self.report = report
        self.start = pd.Timestamp(cfg.start_date)
        self.end = pd.Timestamp(cfg.end_date) + pd.Timedelta(days=1)

    def clean(self, raw):
        r = self.report
        r.add("linhas_lidas", len(raw))

        df = raw.drop_duplicates()
        r.add("dup_linhas_identicas", len(raw) - len(df))

        pid = ints(df["id_pessoa_cliente"])
        ok = (pid.notna() & (pid > 0)).to_numpy(dtype=bool)        # -1 = paciente desconhecido
        r.add("descartado_paciente_invalido", (~ok).sum())
        df, pid = df[ok], pid[ok]

        null_date = df["dat_atendimento"].astype("string").str.strip().str.startswith(rules.NULL_DATE_PREFIXES)
        ok = (~null_date.fillna(False)).to_numpy(dtype=bool)          # 1900-01-01 / 9999-12-31
        r.add("descartado_data_sentinela", (~ok).sum())
        df, pid = df[ok], pid[ok]

        date = pd.to_datetime(df["dat_atendimento"], errors="coerce")
        ok = date.notna().to_numpy()
        r.add("descartado_data_invalida", (~ok).sum())
        df, pid, date = df[ok], pid[ok], date[ok]
        ok = ((date >= self.start) & (date < self.end)).to_numpy()
        r.add("descartado_fora_periodo", (~ok).sum())
        return df[ok], pid[ok].astype("int64"), date[ok].dt.normalize()


class Labeler:
    """Item faturado -> rótulo (regras em config/rules.py). As regex rodam uma vez por descrição
    distinta (milhares), não por linha (milhões)."""

    def __init__(self, cfg):
        self.rules = [(re.compile(p), label) for p, label in cfg.procedure_groups]
        self.re_onco = re.compile(cfg.oncology_pattern)
        self.re_not_onco = re.compile(cfg.oncology_exclude)
        self.re_onco_specialty = re.compile(cfg.oncology_specialties)
        self.empty_specialties = set(rules.EMPTY_SPECIALTIES)
        self.unmatched_by_type = dict(cfg.unmatched_by_type)

    def _rule(self, txt):
        for pattern, label in self.rules:
            if pattern.search(txt):
                return label
        return None

    def label(self, procedure, item_type, specialty):
        proc = norm_text(procedure)
        base = proc.map({u: self._rule(u) for u in proc.unique()})
        type_n = norm_text(item_type)
        spec = norm_text(specialty)

        is_consultation = base.eq("consulta") | type_n.eq("CONSULTA")
        spec_ok = ~spec.isin(self.empty_specialties)
        consultation = ("consulta: " + spec.str.lower()).where(spec_ok, "consulta")

        others = ("outros: " + type_n.str.lower()).where(type_n.ne(""), "outros")
        by_type = type_n.map(self.unmatched_by_type)                  # ex.: honorário sem regra
        others = by_type.where(by_type.notna(), others)
        lab = base.where(base.notna(), others)
        return lab.where(~is_consultation, consultation).astype("string")

    def oncological(self, procedure, specialty):
        proc = norm_text(procedure)
        spec = norm_text(specialty)
        p = proc.map({u: bool(self.re_onco.search(u)) and not self.re_not_onco.search(u)
                      for u in proc.unique()})
        s = spec.map({u: bool(self.re_onco_specialty.search(u)) for u in spec.unique()})
        return (p | s).astype(bool)
