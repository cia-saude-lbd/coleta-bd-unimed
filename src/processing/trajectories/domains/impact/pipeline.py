"""Processamento do impacto dos prestadores (PP2) -> IMPACTOS_PASTA. Duas visões de prestador:
requisitante (o profissional: os procedimentos do custo já processado, CUSTOS_PASTA) e recebedor (a
instituição: lida da view, mês a mês). Etapas:
  0. recebedor: cada competência da view -> linhas com valor dos pacientes com câncer por bucket, em
     _linhas/ (retomável; mantida entre execuções enquanto as regras e o custo usado não mudam)
  1. por bucket: internações (todos os pacientes, do requisitante) e as parciais de prestador x
     procedimento de cada visão (pacientes com câncer), em _staging/
  2. soma dos buckets, ano a ano: prestador_procedimento/ e variabilidade/
  3. pacientes.parquet (todos), prestadores.parquet, procedimentos.parquet, qualidade.json, manifesto.json
Fora a etapa 0, sempre refaz tudo. Se o custo for reprocessado, rode de novo (o manifesto guarda a
assinatura do custo usado; as linhas do recebedor são relidas)."""
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from trajectories.config.config import Config
from trajectories.config.storage import (CUTS, IMPACT_PATIENT_COLUMNS, IMPACT_VIEWS, INSTITUTION_VIEW, PERIOD_COLUMN,
                                         VARIABILITY_COLUMNS, ImpactLayout, OutputLayout)
from trajectories.core.build.quality import QualityReport
from trajectories.core.build.source import ParquetSource
from trajectories.core.log import log
from trajectories.domains.cost.build.series import ALL_CANCERS, CostSeriesBuilder
from trajectories.domains.impact.build.hospitalizations import HospitalizationBuilder
from trajectories.domains.impact.build.institutions import SOURCE_COLUMNS, InstitutionRowBuilder
from trajectories.domains.impact.build.providers import (READ_COLUMNS, ProviderProcedureBuilder, ProviderReducer,
                                                         general_dimensions, has_value, usable)

PROCESSING = "impact"
PERIODS = ("month", "year")
ROWS_VERSION = 1             # mudou o formato de _linhas/? suba a versão: o recebedor é relido


def year_filter(period, year):
    """Filtro de leitura do parquet: as linhas de um ano."""
    if period == "year":
        return [("ano", "==", int(year))]
    return [("mes", ">=", pd.Timestamp(f"{year}-01-01")), ("mes", "<", pd.Timestamp(f"{year + 1}-01-01"))]


def empty_items():
    numeric = {"id_pessoa": "int64", "custo": "float64", "id_prestador": "Int64"}
    return pd.DataFrame({c: pd.Series(dtype="datetime64[ns]" if c == "data" else numeric.get(c, "string"))
                         for c in READ_COLUMNS})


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

    @staticmethod
    def _read_json(path):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def _rows_rules(self, cost_manifest):
        """Do que dependem as linhas do recebedor em _linhas/: as regras das linhas e o custo usado (os
        pacientes com câncer vêm dele)."""
        rules = json.loads(json.dumps(self.cfg.item_rules(), default=str))
        rules.pop("view_itens", None)
        rules["n_buckets"] = int(cost_manifest["config"]["n_buckets"])
        return {"processamento": PROCESSING, "versao_linhas": ROWS_VERSION, "visao": INSTITUTION_VIEW,
                "base_views": str(self.cfg.views_base), **rules,
                "custos": cost_manifest["config"]["assinatura"], "custos_gerado_em": cost_manifest.get("gerado_em")}

    def _prepare_output(self, rows_rules):
        """Apaga só um processamento de impacto anterior (nunca outra pasta). Mantém as linhas do recebedor
        já lidas se as regras delas não mudaram."""
        out = Path(self.cfg.output)
        if out.resolve() == self.cost_dir.resolve():
            raise RuntimeError("The impact output cannot be the cost folder.")
        previous = self._read_json(self.layout.manifest)
        saved_rows = self._read_json(self.layout.rows_rules)
        if previous is not None and previous.get("processamento") != PROCESSING:
            raise RuntimeError(f"{out} holds another processing; refusing to delete it.")
        ours = previous is not None or (saved_rows or {}).get("processamento") == PROCESSING
        if not ours and out.exists() and any(out.iterdir()):
            raise RuntimeError(f"{out} is not empty and is not an impact processing; refusing to delete it.")
        keep_rows = saved_rows == rows_rules
        for child in (out.iterdir() if out.exists() else []):
            if keep_rows and child.name == self.layout.rows_root.name:
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        if saved_rows is not None and not keep_rows:
            log(f"{INSTITUTION_VIEW}: reading the view again (rules or cost processing changed)")
        self.layout.rows_root.mkdir(parents=True, exist_ok=True)
        self.layout.rows_rules.write_text(json.dumps(rows_rules, indent=2, ensure_ascii=False), encoding="utf-8")

    def _signature(self, cost_signature):
        txt = json.dumps({**self.cfg.impact_rules(), "visoes": list(IMPACT_VIEWS), "custos": cost_signature},
                         sort_keys=True, default=str)
        return hashlib.sha1(txt.encode("utf-8")).hexdigest()[:12]

    def months(self, source):
        """Competências da view da instituição no período (+ o ano seguinte: faturamento tardio)."""
        start, end = self.cfg.start_date[:7], f"{int(self.cfg.end_date[:4]) + 1}-12"
        return [m for m in source.months(INSTITUTION_VIEW) if start <= m <= end]

    # ---- etapas
    def stage_institution_rows(self, cancer_ids, n_buckets):
        """Cada competência do recebedor -> linhas com valor dos pacientes com câncer, por bucket, e as
        contagens das dimensões (todos os pacientes). Meses prontos (com marcador) são pulados."""
        view = INSTITUTION_VIEW
        source = ParquetSource(self.cfg.views_base)
        months = self.months(source)
        if not months:
            raise RuntimeError(f"No billing month of '{view}' in {self.cfg.views_base} for the configured period.")
        cancer_ids = pd.Index(cancer_ids)
        for i, ym in enumerate(months, 1):
            marker = self.layout.rows_marker(view, ym)
            if marker.exists():
                continue
            report = QualityReport()
            raw = source.read_month(view, ym, SOURCE_COLUMNS)
            items = InstitutionRowBuilder(self.cfg, report).build(raw)
            del raw
            usable(items, view, report)                # o que fica de fora, em todos os pacientes
            for name, d in general_dimensions(items).items():
                target = self.layout.rows_dimensions(view, name, ym)
                target.parent.mkdir(parents=True, exist_ok=True)
                d.to_parquet(target, index=False)
            keep = items[items["id_pessoa"].isin(cancer_ids).to_numpy() & has_value(items["custo"])]
            for b, part in keep.groupby(keep["id_pessoa"] % n_buckets):
                folder = self.layout.rows_bucket(view, b)
                folder.mkdir(parents=True, exist_ok=True)
                part.to_parquet(folder / f"{ym}.parquet", index=False)
            marker.parent.mkdir(parents=True, exist_ok=True)
            report.save(marker)                        # por último: o mês só conta como pronto aqui
            log(f"{view} {ym} ({i}/{len(months)}): {len(items):,} items, {len(keep):,} of cancer patients")
        return months

    def _institution_rows(self, b):
        files = sorted(self.layout.rows_bucket(INSTITUTION_VIEW, b).glob("*.parquet"))
        parts = [d for d in (pd.read_parquet(f) for f in files) if len(d)]
        return pd.concat(parts, ignore_index=True) if parts else empty_items()

    def _institution_dimensions(self, months):
        """As contagens das dimensões gravadas mês a mês (todos os pacientes)."""
        folder = self.layout.rows_root / INSTITUTION_VIEW / "_dimensoes"
        return [{f.parent.name: pd.read_parquet(f) for f in folder.glob(f"*/{ym}.parquet")} for ym in months]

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
            hospitalized = episodes["id_pessoa"].unique()
            for view in IMPACT_VIEWS:
                institution = view == INSTITUTION_VIEW
                view_items = self._institution_rows(b) if institution else items
                # a internação é sempre a do requisitante (datas do local de atendimento)
                view_items["em_internacao"] = hosp.during(view_items, episodes)
                builder = ProviderProcedureBuilder(view, groups, hospitalized, report, count_usable=not institution)
                for name, part in builder.partials(view_items).items():
                    if part.empty:                     # bucket sem paciente com câncer: nada a somar
                        continue
                    path = self.layout.staging(f"{view}/{name}", b)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    part.to_parquet(path, index=False)
                # recebedor: as dimensões de todos os pacientes vêm da leitura mês a mês
                dims[view].append(builder.cancer_dimensions(view_items) if institution
                                  else builder.dimensions(view_items))
            log(f"impact bucket {b + 1}/{n_buckets}: {len(items):,} procedures, {len(episodes):,} hospitalizations")
        return summaries, dims

    def stage_reduce(self, view, dims):
        """Soma dos buckets, ano a ano: prestador_procedimento/, variabilidade/ e os prestadores."""
        reducer = ProviderReducer(view)
        years_seen, months_seen = set(), set()
        for period in PERIODS:
            col = PERIOD_COLUMN[period]
            pp_files = sorted((self.layout.staging_dir / view / f"pp_{period}").glob("bucket=*.parquet"))
            proc_files = sorted((self.layout.staging_dir / view / f"proc_{period}").glob("bucket=*.parquet"))
            values = [pd.read_parquet(f, columns=[col])[col] for f in pp_files]
            years = sorted({int(y) for v in values
                            for y in (v.dt.year if period == "month" else v).dropna().unique()})
            years_seen |= set(years)
            if period == "month":
                months_seen = {m for v in values for m in v.dropna().unique()}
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
        # o último mês com dado: o último ano pode ser parcial (ex.: 2025 só até junho)
        span = ({"primeiro_mes": pd.Timestamp(min(months_seen)).strftime("%Y-%m"),
                 "ultimo_mes": pd.Timestamp(max(months_seen)).strftime("%Y-%m")} if months_seen else {})
        return reducer.providers(dims), sorted(years_seen), span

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
    def run(self, clean_rows=False):
        """clean_rows=True apaga _linhas/ no fim (economiza disco; a próxima execução relê o recebedor)."""
        cost_manifest = self._cost_manifest()
        n_buckets = int(cost_manifest["config"]["n_buckets"])
        self._prepare_output(self._rows_rules(cost_manifest))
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

        months = self.stage_institution_rows(groups[ALL_CANCERS], n_buckets)
        for ym in months:                      # contadores da leitura do recebedor, com o nome da visão
            for k, v in QualityReport.load(self.layout.rows_marker(INSTITUTION_VIEW, ym)).counts.items():
                report.add(k if k.startswith(f"{INSTITUTION_VIEW}_") else f"{INSTITUTION_VIEW}_{k}", v)
        summaries, dims = self.stage_buckets(n_buckets, groups, report)
        dims[INSTITUTION_VIEW] += self._institution_dimensions(months)

        years, providers, spans = set(), [], {}
        for view in IMPACT_VIEWS:
            view_providers, view_years, spans[view] = self.stage_reduce(view, dims[view])
            providers.append(view_providers)
            years |= set(view_years)
        pd.concat(providers, ignore_index=True).to_parquet(self.layout.providers, index=False)
        # os códigos são os mesmos nas visões: a descrição mais frequente juntando as duas
        procedures = ProviderReducer(None).procedures([d for v in IMPACT_VIEWS for d in dims[v]])
        procedures.to_parquet(self.layout.procedures, index=False)
        report.add("codigos_com_mais_de_uma_descricao", int((procedures["n_descricoes"] > 1).sum()))
        years = sorted(years)

        out = self.stage_patients(patients, summaries)
        report.add("pacientes", len(out))
        report.add("pacientes_internados", int(out["paciente_internado"].sum()))
        report.add("internacoes", int(out["n_internacoes"].sum()))
        report.save(self.layout.quality)
        shutil.rmtree(self.layout.staging_dir, ignore_errors=True)
        if clean_rows:
            shutil.rmtree(self.layout.rows_root, ignore_errors=True)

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
            # 1º e último mês com dado de cada visão: o último ano pode ser parcial (ex.: 2025 até junho)
            "periodo": spans,
            "competencias_recebedor": months,
        }
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        self.layout.rules.write_text(json.dumps(manifest["config"], indent=2, default=str), encoding="utf-8")
        log("done")
        return manifest
