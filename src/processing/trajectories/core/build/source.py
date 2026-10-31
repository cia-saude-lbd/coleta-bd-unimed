"""Reading the downloaded views: <view>/competencia_mes=YYYY-MM/ (utilization),
<view>/parte=NN/ (comorbidities) or the whole folder (pessoa, endereco, drg)."""
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq


class ParquetSource:
    def __init__(self, base):
        self.base = Path(base)

    def exists(self, view):
        return (self.base / view).exists()

    def _subfolders(self, view, prefix):
        folder = self.base / view
        if not folder.exists():
            return []
        return sorted(p.name.split("=", 1)[1]
                      for p in folder.glob(f"{prefix}=*") if p.is_dir())

    def months(self, view):
        return self._subfolders(view, "competencia_mes")

    def parts(self, view):
        return self._subfolders(view, "parte")

    def columns(self, view):
        """Columns of the view (read once: walking the folder every month is slow on the full base)."""
        cache = self.__dict__.setdefault("_columns", {})
        if view not in cache:
            files = sorted(p for p in (self.base / view).rglob("*") if p.is_file())
            cache[view] = pq.read_schema(files[0]).names if files else []
        return cache[view]

    def _project(self, view, columns):
        if columns is None:
            return None
        available = set(self.columns(view))
        return [c for c in columns if c in available]

    def read_month(self, view, ym, columns=None):
        folder = self.base / view / f"competencia_mes={ym}"
        return pd.read_parquet(folder, columns=self._project(view, columns))

    def chunks(self, view):
        """(name, DataFrame) with all columns: one slice at a time if the view is sliced."""
        folder = self.base / view
        parts = self.parts(view)
        if not parts:
            yield "inteira", pd.read_parquet(folder)
        for k in parts:
            yield f"parte={k}", pd.read_parquet(folder / f"parte={k}")

    def read_view(self, view, columns=None):
        folder = self.base / view
        if not folder.exists():
            return None
        cols = self._project(view, columns)
        parts = self.parts(view)
        if not parts:
            return pd.read_parquet(folder, columns=cols)
        dfs = [pd.read_parquet(folder / f"parte={k}", columns=cols) for k in parts]
        dfs = [d for d in dfs if len(d)]
        return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame(columns=cols)
