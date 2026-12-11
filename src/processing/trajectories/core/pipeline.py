"""Pipeline comum aos dois processamentos, em 4 etapas, uma partição por vez (1 mês ou 1 bucket):
  1. linhas         cada competência da view -> linhas por bucket em _staging/ (meses prontos são pulados)
  2. consolidação   por bucket: junta as competências, ordena, grava <items>/
  3. pacientes      resumo + dimensões (pessoa, DRG, CID, comorbidades) + sentinela
  4. detalhes       tabelas por paciente em detalhes/ (+ o que a subclasse grava em after_patients)
A coluna `categoria` (grupos de grupos dos rótulos) é gravada nas linhas e refeita na consolidação; pode
ser refeita sozinha, sem reprocessar: write_categories() (`main.py <processamento> categories`).
O que muda entre clinical e cost (quais linhas, como consolidar e resumir) fica na
subclasse."""
import json
import shutil
from datetime import datetime

import pandas as pd

from trajectories.config.config import Config
from trajectories.config.rules import in_group_order
from trajectories.config.storage import ROWS_PER_BLOCK, OutputLayout
from trajectories.core.build.categories import MANIFEST_KEY as CATEGORIES_KEY
from trajectories.core.build.categories import add_category, save_categories, saved_categories, write_categories
from trajectories.core.build.patients import PatientBuilder, write_details
from trajectories.core.build.quality import QualityReport
from trajectories.core.build.source import ParquetSource
from trajectories.core.log import log


class PipelineBase:
    """A subclasse define: PROCESSING, SOURCE_COLUMNS, SUMMARY_COLUMNS, SUMMARY_READ_COLUMNS,
    N_ITEMS e os métodos builder(report), consolidate(items, report) e summarize(items)."""
    PROCESSING = "clinical"        # chave de config.PROCESSINGS
    SOURCE_COLUMNS = []            # colunas lidas da view
    SUMMARY_COLUMNS = []           # colunas do resumo por paciente (summarize)
    SUMMARY_READ_COLUMNS = []      # colunas das linhas gravadas que summarize() usa (--patients-only)
    N_ITEMS = "n_eventos"          # coluna do resumo com o número de linhas do paciente
    # contadores da etapa de linhas: rebuild_patients os mantém do processamento gravado
    ITEM_COUNTERS = ("linhas_lidas", "dup_", "descartado_", "eventos_gerados", "procedimentos_")

    def __init__(self, cfg=None):
        self.cfg = cfg or Config(self.PROCESSING)
        self.source = ParquetSource(self.cfg.views_base)
        self.layout = OutputLayout(self.cfg.output, self.cfg.items_name)

    # ---- o que a subclasse define
    def builder(self, report):
        raise NotImplementedError

    def consolidate(self, items, report):
        return items

    def summarize(self, items):
        raise NotImplementedError

    def after_patients(self, patients):
        """Tabelas extras que dependem dos pacientes (ex.: séries de custo). Também roda com
        --patients-only."""

    # ---- etapas
    def months(self):
        """Inclui o ano seguinte ao fim do período (faturamento tardio)."""
        start = self.cfg.start_date[:7]
        end = f"{int(self.cfg.end_date[:4]) + 1}-12"
        return [m for m in self.source.months(self.cfg.view_items) if start <= m <= end]

    def stage_rows(self, months=None):
        months = months if months is not None else self.months()
        if not months:
            raise RuntimeError(f"No billing month of '{self.cfg.view_items}' in "
                               f"{self.cfg.views_base} for the configured period.")
        self.layout.months_dir.mkdir(parents=True, exist_ok=True)
        for i, ym in enumerate(months, 1):
            marker = self.layout.month_marker(ym)
            if marker.exists():
                continue
            report = QualityReport()
            raw = self.source.read_month(self.cfg.view_items, ym, self.SOURCE_COLUMNS)
            items = self.builder(report).build(raw, ym)
            del raw
            for b, part in items.groupby(items["id_pessoa"] % self.cfg.n_buckets):
                folder = self.layout.staging_bucket(b)
                folder.mkdir(parents=True, exist_ok=True)
                part.to_parquet(folder / f"{ym}.parquet", index=False)
            report.save(marker)
            log(f"{self.cfg.items_name} {ym} ({i}/{len(months)}): {len(items):,}")

    def stage_consolidation(self):
        report = QualityReport()
        self.layout.items_dir.mkdir(parents=True, exist_ok=True)
        summaries, n = [], 0
        for b in range(self.cfg.n_buckets):
            files = sorted(self.layout.staging_bucket(b).glob("*.parquet"))
            target = self.layout.items_bucket(b)
            if not files:
                target.unlink(missing_ok=True)
                continue
            items = self.consolidate(pd.concat([pd.read_parquet(f) for f in files], ignore_index=True), report)
            # refeita aqui: meses em _staging gravados sem a coluna (ou com outras categorias) também valem
            items = add_category(items, self.cfg.label_categories)
            items.to_parquet(target, index=False, row_group_size=ROWS_PER_BLOCK)
            summaries.append(self.summarize(items))
            n += len(items)
        log(f"consolidated in {self.cfg.n_buckets} buckets")
        return self._join_summaries(summaries), report, n

    def _join_summaries(self, summaries):
        summaries = [s for s in summaries if len(s)]
        return pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame(columns=self.SUMMARY_COLUMNS)

    def stage_patients(self, summary, report):
        patients = PatientBuilder(self.source, self.cfg, report).build(summary, self.N_ITEMS)
        patients.to_parquet(self.layout.patients, index=False)
        log(f"patients: {len(patients):,}")
        return patients

    def stage_details(self, report):
        write_details(self.source, self.layout, self.cfg.n_buckets, report)
        log("dimension details saved")

    # ---- execução
    def _check_rules(self, force):
        """As regras mudaram desde o último processamento? Só continua com force=True."""
        if not self.layout.rules.exists():
            return
        previous = json.loads(self.layout.rules.read_text(encoding="utf-8"))["assinatura"]
        if previous == self.cfg.signature():
            return
        if not force:
            raise RuntimeError(
                f"The rules changed (saved: {previous}, current: {self.cfg.signature()}). Run with "
                "--patients-only if only cancer rules/format changed, or --force to reprocess.")
        shutil.rmtree(self.cfg.output)

    def _total_report(self, consolidation_report):
        report = consolidation_report
        for m in sorted(self.layout.months_dir.glob("*.json")):
            for k, v in QualityReport.load(m).counts.items():
                report.add(k, v)
        return report

    def _write_manifest(self, patients, n_items, months=None, previous=None):
        manifest = dict(previous or {})
        manifest.update({
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "config": self.cfg.to_json(),
            "n_pacientes": int(len(patients)),
            f"n_{self.cfg.items_name}": int(n_items),
            "grupos": in_group_order(patients["grupo"].value_counts().to_dict()),
        })
        if months is not None:
            manifest["competencias"] = months
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return manifest

    def _write_rules(self):
        self.layout.rules.write_text(json.dumps(self.cfg.to_json(), indent=2, default=str), encoding="utf-8")

    def run(self, force=False, months=None, clean_staging=False):
        """Roda as 4 etapas. Retomável: meses já processados são pulados.
        force=True apaga tudo e reprocessa. clean_staging=True apaga _staging no fim
        (economiza disco; a próxima execução reprocessa todos os meses)."""
        if force and self.cfg.output.exists():
            shutil.rmtree(self.cfg.output)
        self._check_rules(force)
        self.cfg.output.mkdir(parents=True, exist_ok=True)
        self._write_rules()
        log(f"base: {self.cfg.views_base} (view {self.cfg.view_items})")
        log(f"output: {self.cfg.output}")

        self.stage_rows(months)
        summary, report, n_items = self.stage_consolidation()
        report = self._total_report(report)
        patients = self.stage_patients(summary, report)
        self.stage_details(report)
        self.after_patients(patients)
        report.save(self.layout.quality)
        manifest = self._write_manifest(
            patients, n_items, months=sorted(p.stem for p in self.layout.months_dir.glob("*.json")))
        manifest = save_categories(self.layout.manifest, self.cfg)
        if clean_staging:
            shutil.rmtree(self.layout.staging_dir, ignore_errors=True)
        log("done")
        return manifest

    def rebuild_patients(self):
        """Refaz só pacientes e detalhes a partir das linhas gravadas, sem ler de novo a view de
        utilização. Para quando mudaram as regras de câncer (DRG/CID) ou o formato dessas tabelas, mas
        não as regras das linhas (bem mais rápido que force=True)."""
        if not self.layout.manifest.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        saved = json.loads(self.layout.rules.read_text(encoding="utf-8"))
        saved.setdefault("view_itens", saved.get("view_eventos"))      # nome antigo da chave
        current = json.loads(json.dumps(self.cfg.item_rules(), default=str))
        changed = [k for k, v in current.items() if saved.get(k) != v]
        if changed:
            raise RuntimeError(f"Row rules changed ({', '.join(changed)}): run with --force.")
        log(f"rebuilding patients and details in {self.cfg.output} ({self.cfg.items_name} kept)")

        summaries, n = [], 0
        for b in range(self.cfg.n_buckets):
            f = self.layout.items_bucket(b)
            if f.exists():
                items = pd.read_parquet(f, columns=self.SUMMARY_READ_COLUMNS)
                summaries.append(self.summarize(items))
                n += len(items)
                log(f"summary of {self.cfg.items_name} {b + 1}/{self.cfg.n_buckets}: {len(items):,}")
        summary = self._join_summaries(summaries)
        report = QualityReport()
        for k, v in QualityReport.load(self.layout.quality).counts.items():
            if k.startswith(self.ITEM_COUNTERS):
                report.add(k, v)
        patients = self.stage_patients(summary, report)
        self.stage_details(report)
        self.after_patients(patients)
        report.save(self.layout.quality)
        self._write_rules()
        previous = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
        manifest = self._write_manifest(patients, n, previous=previous)
        if manifest.get(CATEGORIES_KEY) != saved_categories(self.cfg):
            log(f"WARNING: the categories in {self.cfg.items_name} differ from the current rules: "
                f"run `{self.PROCESSING} categories`")
        log("done")
        return manifest

    def write_categories(self):
        """Refaz só a coluna `categoria` das linhas já gravadas (lê e regrava cada bucket; não lê as views
        nem mexe em pacientes, detalhes e séries). Para quando muda rules.LABEL_CATEGORIES."""
        if not self.layout.manifest.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        log(f"categories of the {self.cfg.items_name} in {self.cfg.output}")
        counts = write_categories([self.layout.items_bucket(b) for b in range(self.cfg.n_buckets)],
                                  self.cfg.label_categories)
        manifest = save_categories(self.layout.manifest, self.cfg)
        log("done")
        return manifest, counts
