"""Consulta do processamento de impacto dos prestadores (não recalcula nada): lê o que a construção gravou
em IMPACTOS_PASTA. Períodos: "month" (coluna mes), "year" (coluna ano) ou "window" (coluna janela_meses: os
N meses a partir da 1ª internação)."""
import json
from pathlib import Path

import pandas as pd

from trajectories.config.storage import ImpactLayout
from trajectories.domains.cost.build.series import ALL_CANCERS


class ImpactRepository:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.layout = ImpactLayout(self.folder)
        if not self.layout.manifest.exists():
            raise FileNotFoundError(f"No impact processing in {self.folder}: run 'impact process' first.")
        self.manifest = json.loads(self.layout.manifest.read_text(encoding="utf-8"))

    def quality(self):
        return json.loads(self.layout.quality.read_text(encoding="utf-8"))

    def patients(self, columns=None, hospitalized_only=False):
        filters = [("paciente_internado", "==", True)] if hospitalized_only else None
        return pd.read_parquet(self.layout.patients, columns=columns, filters=filters)

    def hospitalizations(self, ids=None):
        """Internações (de todos os pacientes, ou só de `ids`)."""
        files = sorted((self.folder / "internacoes").glob("bucket=*.parquet"))
        filters = [("id_pessoa", "in", list(ids))] if ids is not None else None
        parts = [pd.read_parquet(f, filters=filters) for f in files]
        parts = [p for p in parts if len(p)]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    def provider_procedure(self, period="month", view="requisitante", cancer=ALL_CANCERS, cut="geral",
                           cod=None, years=None):
        """Prestador x procedimento x período: custo total, pacientes, custo médio por paciente e desvio,
        custo médio por item e itens por paciente. period="window": a janela de N meses a partir da 1ª
        internação (sem anos; recortes geral, em_internacao e fora_internacao)."""
        if period == "window":
            files = [self.layout.provider_procedure(view, "window")]
        else:
            files = sorted(self.layout.provider_procedure_dir(view, period).glob("ano=*.parquet"))
        if years is not None and period != "window":
            files = [f for f in files if int(f.stem.split("=")[1]) in set(years)]
        filters = [("cancer", "==", cancer), ("recorte", "==", cut)]
        if cod is not None:
            filters.append(("cod_prod_med", "==", str(cod)))
        parts = [pd.read_parquet(f, filters=filters) for f in files]
        parts = [p for p in parts if len(p)]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    def variability(self, period="month", view="requisitante", cancer=ALL_CANCERS, cut="geral", min_providers=1):
        """Procedimento x período: o custo médio por paciente comparado entre os prestadores."""
        v = pd.read_parquet(self.layout.variability(view, period),
                            filters=[("cancer", "==", cancer), ("recorte", "==", cut)])
        return v[v["n_prestadores"] >= min_providers].reset_index(drop=True)

    def providers(self, view="requisitante"):
        p = pd.read_parquet(self.layout.providers)
        return p[p["visao"] == view].reset_index(drop=True)

    def procedures(self):
        return pd.read_parquet(self.layout.procedures)
