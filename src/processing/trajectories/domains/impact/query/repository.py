"""Consulta do processamento de impacto dos prestadores (não recalcula nada): lê o que a construção gravou
em IMPACTOS_PASTA. Períodos: "month" (coluna mes), "year" (coluna ano) ou "window" (coluna janela_meses: os
N meses a partir da 1ª internação)."""
import json
from pathlib import Path

import pandas as pd

from trajectories.config.storage import VARIABILITY_COLUMNS, ImpactLayout
from trajectories.domains.impact.build.sankey import SANKEY_COLUMNS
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
        internação (sem anos; recortes geral, internado_na_internacao e internado_fora_internacao)."""
        if period == "window":
            files = [f for f in [self.layout.provider_procedure(view, "window")] if f.exists()]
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

    def variability(self, period="month", view="requisitante", cancer=ALL_CANCERS, cut="geral", min_providers=1,
                    year=None):
        """Procedimento x período: o custo médio por paciente comparado entre os prestadores. `year`: só
        aquele ano (mês e ano)."""
        f = self.layout.variability(view, period)
        if not f.exists():                             # processamento anterior à janela da internação
            return pd.DataFrame(columns=VARIABILITY_COLUMNS[period])
        filters = [("cancer", "==", cancer), ("recorte", "==", cut)]
        if year is not None and period == "year":
            filters.append(("ano", "==", int(year)))
        elif year is not None and period == "month":
            filters += [("mes", ">=", pd.Timestamp(f"{int(year)}-01-01")),
                        ("mes", "<", pd.Timestamp(f"{int(year) + 1}-01-01"))]
        v = pd.read_parquet(f, filters=filters)
        return v[v["n_prestadores"] >= min_providers].reset_index(drop=True)

    def sankey(self, view="requisitante"):
        """Base do Sankey dos prestadores: paciente x período em volta da 1ª internação x prestador (custo)."""
        f = self.layout.sankey(view)
        return pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=SANKEY_COLUMNS)

    def has_current_cuts(self):
        """Os recortes são os de agora (paciente e, do internado, o item)? Processamentos de antes de
        2026-11-11 tinham em_internacao/fora_internacao com todos os pacientes."""
        return "internado_na_internacao" in self.manifest["config"].get("recortes", [])

    def has_window(self):
        """O processamento tem a janela da internação e o Sankey (feito depois de 2026-11-09)?"""
        return "janela_internacao" in self.manifest

    @property
    def views(self):
        return list(self.manifest["config"]["visoes"])

    def last_month(self, view="requisitante"):
        """O último mês com dado da visão (Timestamp) ou None: o último ano pode ser parcial."""
        month = self.manifest.get("periodo", {}).get(view, {}).get("ultimo_mes")
        return pd.Timestamp(month) if month else None

    def providers(self, view="requisitante"):
        p = pd.read_parquet(self.layout.providers)
        return p[p["visao"] == view].reset_index(drop=True)

    def procedures(self):
        return pd.read_parquet(self.layout.procedures)
