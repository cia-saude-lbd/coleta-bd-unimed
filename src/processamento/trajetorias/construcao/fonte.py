"""Leitura das views baixadas: <view>/competencia_mes=YYYY-MM/ (utilização),
<view>/parte=NN/ (comorbidades) ou a pasta inteira (pessoa, endereco, drg)."""
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq


class FonteParquet:
    def __init__(self, base):
        self.base = Path(base)

    def existe(self, view):
        return (self.base / view).exists()

    def _subpastas(self, view, prefixo):
        pasta = self.base / view
        if not pasta.exists():
            return []
        return sorted(p.name.split("=", 1)[1]
                      for p in pasta.glob(f"{prefixo}=*") if p.is_dir())

    def meses(self, view):
        return self._subpastas(view, "competencia_mes")

    def partes(self, view):
        return self._subpastas(view, "parte")

    def colunas(self, view):
        arqs = sorted(p for p in (self.base / view).rglob("*") if p.is_file())
        return pq.read_schema(arqs[0]).names if arqs else []

    def _projetar(self, view, columns):
        if columns is None:
            return None
        disp = set(self.colunas(view))
        return [c for c in columns if c in disp]

    def ler_mes(self, view, ym, columns=None):
        pasta = self.base / view / f"competencia_mes={ym}"
        return pd.read_parquet(pasta, columns=self._projetar(view, columns))

    def pedacos(self, view):
        """(nome, DataFrame) com todas as colunas: uma fatia por vez se a view for fatiada."""
        pasta = self.base / view
        partes = self.partes(view)
        if not partes:
            yield "inteira", pd.read_parquet(pasta)
        for k in partes:
            yield f"parte={k}", pd.read_parquet(pasta / f"parte={k}")

    def ler_view(self, view, columns=None):
        pasta = self.base / view
        if not pasta.exists():
            return None
        cols = self._projetar(view, columns)
        partes = self.partes(view)
        if not partes:
            return pd.read_parquet(pasta, columns=cols)
        dfs = [pd.read_parquet(pasta / f"parte={k}", columns=cols) for k in partes]
        dfs = [d for d in dfs if len(d)]
        return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame(columns=cols)
