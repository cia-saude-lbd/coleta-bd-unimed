"""Processamento do impacto dos prestadores (PP2): procedimentos do custo já processado (CUSTOS_PASTA) ->
IMPACTOS_PASTA. Não lê as views. Sempre refaz tudo (lê só o custo, sem as etapas longas das views):
  1. por bucket: internações (todos os pacientes) e as parciais de prestador x procedimento (pacientes
     com câncer), em _staging/
  2. soma dos buckets, ano a ano: prestador_procedimento/ e variabilidade/
  3. pacientes.parquet (todos), prestadores.parquet, procedimentos.parquet, qualidade.json, manifesto.json
Se o custo for reprocessado, rode de novo (o manifesto guarda a assinatura do custo usado)."""
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from trajectories.config.config import Config
from trajectories.config.storage import (CUTS, IMPACT_PATIENT_COLUMNS, IMPACT_VIEWS, PERIOD_COLUMN, VARIABILITY_COLUMNS,
                                         ImpactLayout, OutputLayout)
from trajectories.core.build.quality import QualityReport
from trajectories.core.log import log
from trajectories.domains.cost.build.series import CostSeriesBuilder
from trajectories.domains.impact.build.hospitalizations import HospitalizationBuilder
from trajectories.domains.impact.build.providers import READ_COLUMNS, ProviderProcedureBuilder, ProviderReducer

PROCESSING = "impact"
PERIODS = ("month", "year")


def year_filter(period, year):
    """Filtro de leitura do parquet: as linhas de um ano."""
    if period == "year":
        return [("ano", "==", int(year))]
    return [("mes", ">=", pd.Timestamp(f"{year}-01-01")), ("mes", "<", pd.Timestamp(f"{year + 1}-01-01"))]


class ImpactPipeline:
    def __init__(self, cfg=None, cost_output=None):
        self.cfg = cfg or Config(PROCESSING)
        self.cost_dir = Path(cost_output) if cost_output else Config("cost", views_base=self.cfg.views_base).output
        self.cost = OutputLayout(self.cost_dir, "procedimentos")
        self.layout = ImpactLayout(self.cfg.output)

    # ---- entrada e saída
    def _cost_manifest(self):
        if not self.cost.manifest.exists():
            raise RuntimeError(f"No cost processing in {self.cost_dir}: run 'cost process' first.")
        return json.loads(self.cost.manifest.read_text(encoding="utf-8"))

    def _prepare_output(self):
        """Apaga só um processamento de impacto anterior; nunca outra pasta."""
        out = Path(self.cfg.output)
        if out.resolve() == self.cost_dir.resolve():
            raise RuntimeError("The impact output cannot be the cost folder.")
        if self.layout.manifest.exists():
            previous = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
            if previous.get("processamento") != PROCESSING:
                raise RuntimeError(f"{out} holds another processing; refusing to delete it.")
        elif out.exists() and any(out.iterdir()):
            raise RuntimeError(f"{out} is not empty and is not an impact processing; refusing to delete it.")
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)

    def _signature(self, cost_signature):
        txt = json.dumps({**self.cfg.impact_rules(), "custos": cost_signature}, sort_keys=True, default=str)
        return hashlib.sha1(txt.encode("utf-8")).hexdigest()[:12]

    # ---- etapas
    def stage_buckets(self, n_buckets, groups, report):
        """Internações e parciais de cada bucket. Devolve o resumo de internação por paciente e as
        contagens das dimensões de cada visão."""
        hosp = HospitalizationBuilder(self.cfg)
        summaries, dims = [], {v: [] for v in IMPACT_VIEWS}
        for b in range(n_buckets):
            f = self.cost.items_bucket(b)
            if not f.exists():
                continue
            items = pd.read_parquet(f, columns=READ_COLUMNS)
            report.add("itens_lidos", len(items))
            episodes = hosp.episodes(items)
            target = self.layout.hospitalizations_bucket(b)
            target.parent.mkdir(parents=True, exist_ok=True)
            episodes.to_parquet(target, index=False)
            summaries.append(hosp.summary(episodes))
            items["em_internacao"] = hosp.during(items, episodes)
            for view in IMPACT_VIEWS:
                builder = ProviderProcedureBuilder(view, groups, episodes["id_pessoa"].unique(), report)
                for name, part in builder.partials(items).items():
                    if part.empty:                     # bucket sem paciente com câncer: nada a somar
                        continue
                    path = self.layout.staging(f"{view}/{name}", b)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    part.to_parquet(path, index=False)
                dims[view].append(builder.dimensions(items))
            log(f"impact bucket {b + 1}/{n_buckets}: {len(items):,} procedures, {len(episodes):,} hospitalizations")
        return summaries, dims

    def stage_reduce(self, view, dims):
        """Soma dos buckets, ano a ano: prestador_procedimento/, variabilidade/ e as dimensões."""
        reducer = ProviderReducer(view)
        years_seen = set()
        for period in PERIODS:
            col = PERIOD_COLUMN[period]
            pp_files = sorted((self.layout.staging_dir / view / f"pp_{period}").glob("bucket=*.parquet"))
            proc_files = sorted((self.layout.staging_dir / view / f"proc_{period}").glob("bucket=*.parquet"))
            values = [pd.read_parquet(f, columns=[col])[col] for f in pp_files]
            years = sorted({int(y) for v in values
                            for y in (v.dt.year if period == "month" else v).dropna().unique()})
            years_seen |= set(years)
            variability = []
            for y in years:
                flt = year_filter(period, y)
                pp = reducer.provider_procedure([pd.read_parquet(f, filters=flt) for f in pp_files], period)
                target = self.layout.provider_procedure(view, period, y)
                target.parent.mkdir(parents=True, exist_ok=True)
                pp.to_parquet(target, index=False)
                variability.append(reducer.variability(pp, [pd.read_parquet(f, filters=flt) for f in proc_files],
                                                       period))
            var = (pd.concat(variability, ignore_index=True) if variability
                   else pd.DataFrame(columns=VARIABILITY_COLUMNS[period]))
            target = self.layout.variability(view, period)
            target.parent.mkdir(parents=True, exist_ok=True)
            var.to_parquet(target, index=False)
            log(f"{view} {period}: {len(years)} years, {len(var):,} procedure x period x cancer x cut rows")
        return reducer.providers(dims), reducer.procedures(dims), sorted(years_seen)

    def stage_patients(self, patients, summaries):
        """Todos os pacientes do custo, com a internação (a 1ª internação é a sentinela de internação)."""
        parts = [s for s in summaries if len(s)]
        summary = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["id_pessoa"])
        out = patients.merge(summary, on="id_pessoa", how="left")
        out["paciente_internado"] = out["paciente_internado"].astype("boolean").fillna(False).astype(bool)
        out["n_internacoes"] = out["n_internacoes"].fillna(0).astype(int)
        out["dias_internado"] = out["dias_internado"].fillna(0).astype(int)
        out["primeira_internacao"] = pd.to_datetime(out["primeira_internacao"])
        out = out[IMPACT_PATIENT_COLUMNS]
        out.to_parquet(self.layout.patients, index=False)
        return out

    # ---- execução
    def run(self):
        cost_manifest = self._cost_manifest()
        n_buckets = int(cost_manifest["config"]["n_buckets"])
        self._prepare_output()
        log(f"cost: {self.cost_dir} (rules {cost_manifest['config']['assinatura']})")
        log(f"output: {self.cfg.output}")
        report = QualityReport()
        report.notes["recortes"] = list(CUTS)
        report.notes["visoes"] = list(IMPACT_VIEWS)

        cancer_types = list(self.cfg.drg_cancers)
        patients = pd.read_parquet(self.cost.patients, columns=["id_pessoa", "grupo", "tipo_cancer",
                                                                *[f"cancer_{t}" for t in cancer_types],
                                                                "sentinela_data"])
        groups = CostSeriesBuilder(cancer_types).cancer_groups(patients)
        summaries, dims = self.stage_buckets(n_buckets, groups, report)

        years, providers = set(), []
        for i, view in enumerate(IMPACT_VIEWS):
            view_providers, procedures, view_years = self.stage_reduce(view, dims[view])
            providers.append(view_providers)
            years |= set(view_years)
            if i == 0:                         # os códigos são os mesmos em todas as visões
                procedures.to_parquet(self.layout.procedures, index=False)
                report.add("codigos_com_mais_de_uma_descricao", int((procedures["n_descricoes"] > 1).sum()))
        pd.concat(providers, ignore_index=True).to_parquet(self.layout.providers, index=False)
        years = sorted(years)

        out = self.stage_patients(patients, summaries)
        report.add("pacientes", len(out))
        report.add("pacientes_internados", int(out["paciente_internado"].sum()))
        report.add("internacoes", int(out["n_internacoes"].sum()))
        report.save(self.layout.quality)
        shutil.rmtree(self.layout.staging_dir, ignore_errors=True)

        signature = self._signature(cost_manifest["config"]["assinatura"])
        manifest = {
            "processamento": PROCESSING,
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "config": {**self.cfg.impact_rules(), "visoes": list(IMPACT_VIEWS), "recortes": list(CUTS),
                       "canceres": list(groups), "saida": str(self.cfg.output), "assinatura": signature},
            "custos": {"pasta": str(self.cost_dir), "assinatura": cost_manifest["config"]["assinatura"],
                       "gerado_em": cost_manifest.get("gerado_em")},
            "n_pacientes": int(len(out)),
            "n_pacientes_internados": int(out["paciente_internado"].sum()),
            "n_internacoes": int(out["n_internacoes"].sum()),
            "anos": years,
        }
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        self.layout.rules.write_text(json.dumps(manifest["config"], indent=2, default=str), encoding="utf-8")
        log("done")
        return manifest
