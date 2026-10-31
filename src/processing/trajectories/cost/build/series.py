"""Cost series: procedures -> cost of each patient per month and per year, and the cost of all
patients of each cancer summed. Built after the patients (the cancer of each one comes from there)
and saved in series/; the query only reads.

custo = sum of the known cost (items without value count 0 and go to n_sem_valor).
Only periods with some procedure are saved; the query fills the empty ones with 0."""
import pandas as pd

from trajectories.config.storage import COST_BY_CANCER_COLUMNS, PERIOD_COLUMN, SERIES_COLUMNS, SERIES_MEASURES

READ_COLUMNS = ["id_pessoa", "data", "custo", "oncologico"]
ALL_CANCERS = "3 cânceres"             # the 3 together, each patient only once


class CostSeriesBuilder:
    def __init__(self, cancer_types):
        self.cancer_types = list(cancer_types)

    @staticmethod
    def monthly(items):
        """1 row per patient and month with a procedure."""
        if items.empty:
            return pd.DataFrame(columns=SERIES_COLUMNS["month"])
        df = pd.DataFrame({
            "id_pessoa": items["id_pessoa"],
            "mes": items["data"].dt.to_period("M").dt.start_time,
            "custo": items["custo"],
            "custo_oncologico": items["custo"].where(items["oncologico"].fillna(False).astype(bool)),
            "sem_valor": items["custo"].isna(),
        })
        g = df.groupby(["id_pessoa", "mes"])
        out = pd.DataFrame({
            "custo": g["custo"].sum(),
            "custo_oncologico": g["custo_oncologico"].sum(),
            "n_procedimentos": g.size(),
            "n_sem_valor": g["sem_valor"].sum(),
        }).reset_index()
        return out[SERIES_COLUMNS["month"]]

    @staticmethod
    def yearly(monthly):
        """Monthly series summed per year."""
        if monthly.empty:
            return pd.DataFrame(columns=SERIES_COLUMNS["year"])
        out = (monthly.assign(ano=monthly["mes"].dt.year).groupby(["id_pessoa", "ano"])[SERIES_MEASURES]
               .sum().reset_index())
        return out[SERIES_COLUMNS["year"]]

    def cancer_groups(self, patients):
        """{cancer: patient ids}. Who has 2 types enters both; in ALL_CANCERS, only once."""
        flags = patients.set_index("id_pessoa")[[f"cancer_{t}" for t in self.cancer_types]]
        flags = flags.fillna(False).astype(bool)
        groups = {t: set(flags.index[flags[f"cancer_{t}"]]) for t in self.cancer_types}
        groups[ALL_CANCERS] = set(flags.index[flags.any(axis=1)])
        return groups

    @staticmethod
    def by_cancer(series, period, groups):
        """Sum of the series of each set of patients per cancer and period; n_pacientes = patients
        with a procedure in the period. Can run per bucket and be summed (each patient is in one
        bucket only)."""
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
    """Reads the procedures bucket by bucket and saves series/mensal, series/anual and the cost per
    cancer."""
    builder = CostSeriesBuilder(cancer_types)
    groups = builder.cancer_groups(patients)
    totals = {p: [] for p in PERIOD_COLUMN}
    for b in range(n_buckets):
        f = layout.items_bucket(b)
        items = pd.read_parquet(f, columns=READ_COLUMNS) if f.exists() else pd.DataFrame()
        series = {"month": builder.monthly(items)}
        series["year"] = builder.yearly(series["month"])
        for period, s in series.items():
            target = layout.series_bucket(period, b)
            target.parent.mkdir(parents=True, exist_ok=True)
            s.to_parquet(target, index=False)
            totals[period].append(builder.by_cancer(s, period, groups))
    for period, parts in totals.items():
        builder.add_up(parts, period).to_parquet(layout.cost_by_cancer(period), index=False)
