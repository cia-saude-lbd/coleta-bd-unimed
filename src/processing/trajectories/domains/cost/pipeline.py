"""Processamento de custo: view do requisitante (a mesma do clínico) -> procedimentos (todos os itens,
com seu custo corrigido pela inflação), em
CUSTOS_PASTA. As etapas, a tabela de pacientes e a identificação dos 3 cânceres
(DRG + CID) são as do pipeline do core: o grupo de cada paciente é o mesmo do clínico.
Depois dos pacientes, grava as séries de custo (por paciente, por mês e ano, e por câncer) em series/.
A inflação pode ser refeita sozinha, sem ler as views: write_inflation() (`main.py cost inflation`).
O custo de medicamento e material é imputado depois, com preços públicos e a quantidade da executante:
write_imputation() (`main.py cost impute`, depois de `cost prices`). Rodar `cost process` de novo apaga
a imputação: rode `cost prices` e `cost impute` outra vez."""
import json
import os
from datetime import datetime

import pandas as pd

from trajectories.config.storage import PROCEDURE_SUMMARY_COLUMNS, ROWS_PER_BLOCK
from trajectories.core.pipeline import PipelineBase, log
from trajectories.domains.cost.build.drug_prices.imputation import (IMPUTATION_KEY, UNLINKED_WARNING,
                                                                coverage, executante_only, fractional_codes,
                                                                impute, lines_with_codes, load_prices,
                                                                price_series, unlinked_summary)
from trajectories.domains.cost.build.drug_prices.price_table import PRICES_FOLDER
from trajectories.domains.cost.build.drug_prices.quantities import QuantityStore
from trajectories.domains.cost.build.inflation import FROM_EXECUTANTE, IMPUTED, add_inflation, inflation_table
from trajectories.domains.cost.build.procedures import SOURCE_COLUMNS, ProcedureBuilder, sort_items, summary_per_patient
from trajectories.domains.cost.build.series import write_series

INFLATION_KEY = "inflacao"           # no manifesto: a inflação aplicada no custo dos procedimentos


def _records(df):
    """DataFrame -> lista de dicts só com tipos do JSON (números do numpy viram números, não texto)."""
    return json.loads(df.to_json(orient="records", force_ascii=False)) if len(df) else []


class CostPipeline(PipelineBase):
    PROCESSING = "cost"
    SOURCE_COLUMNS = SOURCE_COLUMNS
    SUMMARY_COLUMNS = PROCEDURE_SUMMARY_COLUMNS
    SUMMARY_READ_COLUMNS = ["id_pessoa", "data", "custo", "oncologico", "rotulo"]
    N_ITEMS = "n_procedimentos"

    def __init__(self, cfg=None):
        super().__init__(cfg)
        self.inflation = inflation_table(self.cfg.inflation_index, self.cfg.inflation_base_month)

    def builder(self, report):
        return ProcedureBuilder(self.cfg, report)

    def consolidate(self, items, report):
        # refeita aqui, como a categoria: meses em _staging sem a inflação (ou com outra) também valem
        return add_inflation(sort_items(items), self.inflation)

    def summarize(self, items):
        return summary_per_patient(items)

    def after_patients(self, patients):
        write_series(self.layout, self.cfg.n_buckets, patients, list(self.cfg.drg_cancers))
        log("cost series saved")

    def _save_inflation(self):
        """Registra a inflação aplicada nos procedimentos: a tabela em inflacao.parquet e as regras no
        manifesto."""
        self.inflation.to_parquet(self.layout.inflation, index=False)
        manifest = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
        manifest[INFLATION_KEY] = self.cfg.inflation_rules()
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return manifest

    def run(self, force=False, months=None, clean_staging=False):
        super().run(force=force, months=months, clean_staging=clean_staging)
        log("medicines and materials without cost: run `cost prices` and `cost impute` to impute them")
        return self._save_inflation()

    def rebuild_patients(self):
        manifest = super().rebuild_patients()
        if manifest.get(INFLATION_KEY) != self.cfg.inflation_rules():
            log("WARNING: the inflation in the procedures differs from the current rules: run `cost inflation`")
        return manifest

    def write_inflation(self):
        """Refaz só o custo corrigido, sem ler as views: em cada bucket de procedimentos, custo =
        custo_tabela × fator do mês (processamento de antes da inflação: o custo gravado é o de tabela); depois
        o custo_total dos pacientes e as séries. Não mexe nas outras colunas, nos detalhes nem na data do
        manifesto (o impact não relê o recebedor). Para quando muda a inflação (rules.INFLATION_INDEX,
        rules.INFLATION_BASE_MONTH ou config/ipca_mensal.csv)."""
        if not self.layout.manifest.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        log(f"inflation ({self.cfg.inflation_index}, base {self.cfg.inflation_base_month}) in {self.cfg.output}")
        totals = []
        for b in range(self.cfg.n_buckets):
            path = self.layout.items_bucket(b)
            if not path.exists():
                continue
            items = add_inflation(pd.read_parquet(path), self.inflation)
            tmp = path.with_name(path.name + ".tmp")       # se cair no meio, o arquivo antigo fica inteiro
            items.to_parquet(tmp, index=False, row_group_size=ROWS_PER_BLOCK)
            os.replace(tmp, path)
            totals.append(items.groupby("id_pessoa")["custo"].sum(min_count=1))
            log(f"inflation {b + 1}/{self.cfg.n_buckets}: {len(items):,} procedures")
        patients = pd.read_parquet(self.layout.patients)
        total = pd.concat(totals) if totals else pd.Series(dtype="float64")
        patients["custo_total"] = patients["id_pessoa"].map(total)     # como em summary_per_patient
        patients.to_parquet(self.layout.patients, index=False)
        self.after_patients(patients)
        manifest = self._save_inflation()
        log("done")
        return manifest

    def _replace_items(self, path, items):
        tmp = path.with_name(path.name + ".tmp")           # se cair no meio, o arquivo antigo fica inteiro
        items.to_parquet(tmp, index=False, row_group_size=ROWS_PER_BLOCK)
        os.replace(tmp, path)

    def write_imputation(self, redo_quantities=False):
        """Imputa o custo de medicamento e material (drug_prices/imputation.py), sem reprocessar: soma a
        quantidade da executante (retomável, em <custos>/imputacao/), preenche custo_impu_med_mat,
        qtd_impu_med_mat e qtd_veio_da_executante em cada bucket de procedimentos e refaz o custo corrigido, o custo_total e o
        n_sem_valor dos pacientes e as séries. Precisa da tabela de preços (`cost prices`).
        redo_quantities=True relê a executante inteira."""
        if not self.layout.manifest.exists():
            raise RuntimeError(f"No processing in {self.cfg.output}: run process first.")
        table = load_prices(self.layout.root)
        prices = price_series(table)
        log(f"imputation of medicines and materials in {self.cfg.output}: {len(prices):,} codes with price")
        store = QuantityStore(self.layout.root)
        report = store.write(self.source, self.cfg, redo=redo_quantities)
        fractional = fractional_codes(table, store.per_code())
        log(f"{len(fractional):,} codes billed in fractions (mL, drop, UI, g): counted as 1 unit")

        totals, without_value, covered, only, n_fractional = [], [], [], [], 0
        for b in range(self.cfg.n_buckets):
            path = self.layout.items_bucket(b)
            if not path.exists():
                continue
            quantities = store.bucket(b)
            items = add_inflation(impute(pd.read_parquet(path), prices, quantities, fractional), self.inflation)
            n_fractional += lines_with_codes(items[items[IMPUTED].notna()], fractional)
            self._replace_items(path, items)
            totals.append(items.groupby("id_pessoa")["custo"].sum(min_count=1))
            without_value.append(items["custo"].isna().groupby(items["id_pessoa"]).sum())
            covered.append(coverage(items, self.inflation))
            only.append(executante_only(items, prices, quantities))
            log(f"imputation {b + 1}/{self.cfg.n_buckets}: {int(items[IMPUTED].notna().sum()):,} "
                f"of {len(items):,} procedures with imputed cost")

        patients = pd.read_parquet(self.layout.patients)
        total = pd.concat(totals) if totals else pd.Series(dtype="float64")
        patients["custo_total"] = patients["id_pessoa"].map(total)              # como em summary_per_patient
        patients["n_sem_valor"] = patients["id_pessoa"].map(pd.concat(without_value) if without_value
                                                            else pd.Series(dtype="int64"))
        patients.to_parquet(self.layout.patients, index=False)
        self.after_patients(patients)
        return self._save_imputation(store, report, covered, only, prices, fractional, n_fractional)

    def _save_imputation(self, store, report, covered, only, prices, fractional, n_fractional):
        """imputacao/manifesto.json (tudo) e o resumo no manifesto do processamento."""
        cov = [c for c in covered if len(c)]
        cov = (pd.concat(cov).groupby(["tipo", "ano", FROM_EXECUTANTE]).sum().reset_index()
               if cov else pd.DataFrame())
        only = [o for o in only if len(o)]
        only = pd.concat(only).groupby("tipo").sum().reset_index() if only else pd.DataFrame()
        unlinked = unlinked_summary(store.unlinked(), prices, self.inflation)
        price_manifest = self.layout.root / PRICES_FOLDER / "manifesto.json"
        price_info = json.loads(price_manifest.read_text(encoding="utf-8")) if price_manifest.exists() else {}
        out_lines = int(unlinked["linhas"].sum()) if len(unlinked) else 0
        out_value = float(unlinked["custo_corrigido_que_teria"].sum()) if len(unlinked) else 0.0
        imputed = float(cov["custo_impu_corrigido"].sum()) if len(cov) else 0.0
        summary = {
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "linhas_med_mat": int(cov["linhas"].sum()) if len(cov) else 0,
            "linhas_com_custo_imputado": int(cov["linhas_com_preco"].sum()) if len(cov) else 0,
            "linhas_qtd_executante": int(cov.loc[cov[FROM_EXECUTANTE], "linhas"].sum()) if len(cov) else 0,
            "linhas_fracionadas_contadas_1": n_fractional,
            "codigos_fracionados": int(len(fractional)),
            "custo_impu_corrigido_total": round(imputed, 2),
            "fora_executante_sem_solicitacao": {"linhas": out_lines, "custo_corrigido_que_teria": round(out_value, 2)},
            "aviso": UNLINKED_WARNING,
        }
        full = {
            **summary,
            "regras": {
                "custo_impu_med_mat": "preco_tabela do código (precos_publicos) × qtd_impu_med_mat, na escala do "
                                      "custo_tabela",
                "custo": "(custo_tabela + custo_impu_med_mat) × fator do mês",
                "quantidade": "a da executante pelo item (id_solic + cod_prod_med), dividida entre as linhas do "
                              "requisitante do mesmo item (qtd_veio_da_executante = True); sem ligação: 1 unidade "
                              "(False)",
                "fracionados": "código com conteúdo (UI, >= 5 mL ou >= 10 g), preço por unidade e quantidade mediana "
                               ">= 5 na executante: cobrado em fração; conta 1 (qtd_veio_da_executante = False)",
                "fora": "linhas da executante sem solicitação; itens só da executante",
            },
            "precos": {k: price_info.get(k) for k in ("gerado_em", "fontes", "preco_cmed", "inflacao")},
            "executante": report.counts,
            "cobertura": _records(cov),
            "fora_executante_sem_solicitacao_por_ano": _records(unlinked),
            "so_executante_com_solicitacao": _records(only),
            "lista_codigos_fracionados": _records(fractional),
        }
        store.save_manifest(full)
        manifest = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
        manifest[IMPUTATION_KEY] = summary
        self.layout.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        log(f"imputed: {summary['linhas_com_custo_imputado']:,} of {summary['linhas_med_mat']:,} medicine/material "
            f"lines, R$ {imputed:,.0f} (corrected)")
        log(f"fractional codes: {len(fractional):,} ({n_fractional:,} lines counted as 1 unit)")
        log(f"LEFT OUT: {out_lines:,} executante lines without request (R$ {out_value:,.0f} corrected) - see "
            f"{store.manifest}")
        log("done")
        return full

