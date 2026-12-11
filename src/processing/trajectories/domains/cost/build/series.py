"""Séries de custo: procedimentos -> custo de cada paciente por dia, mês e ano (bottom-up: o diário
sai dos procedimentos, o mensal é a soma do diário e o anual a soma do mensal), e o custo de todos os
pacientes de cada câncer somado. Construídas depois dos pacientes (o câncer de cada um vem de lá) e
gravadas em series/; a consulta só lê. O procedimento de cada cobrança, com o seu custo, fica nos
buckets de procedimentos/.

custo = soma do custo conhecido, já corrigido pela inflação (itens sem valor contam 0 e vão para
n_sem_valor; ver inflation.py).
Só são gravados períodos com algum procedimento; a consulta preenche os vazios com 0."""
import pandas as pd

from trajectories.config.storage import (BY_CANCER_PERIODS, COST_BY_CANCER_COLUMNS, PERIOD_COLUMN, SERIES_COLUMNS,
                                         SERIES_MEASURES)
from trajectories.core.log import log

READ_COLUMNS = ["id_pessoa", "data", "custo", "oncologico"]
ALL_CANCERS = "3 cânceres"             # os 3 juntos, cada paciente uma vez só


class CostSeriesBuilder:
    def __init__(self, cancer_types):
        self.cancer_types = list(cancer_types)

    @staticmethod
    def daily(items):
        """1 linha por paciente e dia com procedimento: a base do bottom-up."""
        if items.empty:
            return pd.DataFrame(columns=SERIES_COLUMNS["day"])
        df = pd.DataFrame({
            "id_pessoa": items["id_pessoa"],
            "dia": items["data"].dt.normalize(),
            "custo": items["custo"],
            "custo_oncologico": items["custo"].where(items["oncologico"].fillna(False).astype(bool)),
            "sem_valor": items["custo"].isna(),
        })
        g = df.groupby(["id_pessoa", "dia"])
        out = pd.DataFrame({
            "custo": g["custo"].sum(),
            "custo_oncologico": g["custo_oncologico"].sum(),
            "n_procedimentos": g.size(),
            "n_sem_valor": g["sem_valor"].sum(),
        }).reset_index()
        return out[SERIES_COLUMNS["day"]]

    @staticmethod
    def monthly(daily):
        """Série diária somada por mês."""
        if daily.empty:
            return pd.DataFrame(columns=SERIES_COLUMNS["month"])
        out = (daily.assign(mes=daily["dia"].dt.to_period("M").dt.start_time)
               .groupby(["id_pessoa", "mes"])[SERIES_MEASURES].sum().reset_index())
        return out[SERIES_COLUMNS["month"]]

    @staticmethod
    def yearly(monthly):
        """Série mensal somada por ano."""
        if monthly.empty:
            return pd.DataFrame(columns=SERIES_COLUMNS["year"])
        out = (monthly.assign(ano=monthly["mes"].dt.year).groupby(["id_pessoa", "ano"])[SERIES_MEASURES]
               .sum().reset_index())
        return out[SERIES_COLUMNS["year"]]

    def cancer_groups(self, patients):
        """{câncer: ids dos pacientes}. Quem tem 2 tipos entra nos dois; em ALL_CANCERS, uma vez só."""
        flags = patients.set_index("id_pessoa")[[f"cancer_{t}" for t in self.cancer_types]]
        flags = flags.fillna(False).astype(bool)
        groups = {t: set(flags.index[flags[f"cancer_{t}"]]) for t in self.cancer_types}
        groups[ALL_CANCERS] = set(flags.index[flags.any(axis=1)])
        return groups

    @staticmethod
    def by_cancer(series, period, groups):
        """Soma das séries de cada conjunto de pacientes por câncer e período; n_pacientes = pacientes
        com procedimento no período. Pode rodar por bucket e ser somada (cada paciente está em um
        bucket só)."""
        col = PERIOD_COLUMN[period]
        parts = []
        for cancer, ids in groups.items():
            s = series[series["id_pessoa"].isin(ids)]
            if s.empty:
                continue
            g = s.groupby(col)
            t = g[SERIES_MEASURES].sum()
            t["n_pacientes"] = g["id_pessoa"].nunique()
            parts.append(t.reset_index().assign(cancer=cancer))
        if not parts:
            return pd.DataFrame(columns=COST_BY_CANCER_COLUMNS[period])
        return pd.concat(parts, ignore_index=True)[COST_BY_CANCER_COLUMNS[period]]

    @staticmethod
    def add_up(parts, period):
        col = PERIOD_COLUMN[period]
        parts = [p for p in parts if len(p)]
        if not parts:
            return pd.DataFrame(columns=COST_BY_CANCER_COLUMNS[period])
        measures = [*SERIES_MEASURES, "n_pacientes"]
        out = pd.concat(parts, ignore_index=True).groupby(["cancer", col])[measures].sum().reset_index()
        return out.sort_values(["cancer", col], kind="stable")[COST_BY_CANCER_COLUMNS[period]]


def write_series(layout, n_buckets, patients, cancer_types):
    """Lê os procedimentos bucket a bucket e grava series/diario, series/mensal, series/anual e o
    custo por câncer."""
    builder = CostSeriesBuilder(cancer_types)
    groups = builder.cancer_groups(patients)
    totals = {p: [] for p in BY_CANCER_PERIODS}
    for b in range(n_buckets):
        f = layout.items_bucket(b)
        items = pd.read_parquet(f, columns=READ_COLUMNS) if f.exists() else pd.DataFrame()
        series = {"day": builder.daily(items)}
        series["month"] = builder.monthly(series["day"])
        series["year"] = builder.yearly(series["month"])
        log(f"series bucket {b + 1}/{n_buckets}: {len(items):,} procedures, {len(series['day']):,} patient-days")
        for period, s in series.items():
            target = layout.series_bucket(period, b)
            target.parent.mkdir(parents=True, exist_ok=True)
            s.to_parquet(target, index=False)
            if period in totals:
                totals[period].append(builder.by_cancer(s, period, groups))
    for period, parts in totals.items():
        builder.add_up(parts, period).to_parquet(layout.cost_by_cancer(period), index=False)
