"""Processamentos de pacientes — linha de comando (main.py). Três processamentos:
  clinical  view requisitante -> eventos clínicos          (TRAJETORIAS_PASTA)
  cost      view requisitante -> procedimentos e custo     (CUSTOS_PASTA)
  impact    custo + view recebedor -> impacto dos prestadores, PP2 (IMPACTOS_PASTA)

    python main.py clinical process [--base FOLDER] [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--force]
    python main.py clinical process --patients-only   # refaz só pacientes e detalhes (linhas mantidas)
    python main.py clinical categories                # refaz só a coluna categoria dos eventos
    python main.py clinical quality                   # o que foi descartado, e os grupos
    python main.py clinical app                       # app de consulta (Streamlit)
    python main.py cost process [...]                 # mesmas opções do clinical
    python main.py cost quality
    python main.py cost app
    python main.py cost categories                    # refaz só a coluna categoria dos procedimentos
    python main.py cost inflation                     # refaz só o custo corrigido pela inflação (e as séries)
    python main.py cost prices [--sources-only]       # preço público de cada código de medicamento e material
    python main.py cost impute [--redo-quantities]    # depois do prices: custo imputado de medicamento e material
                                                      (preço × quantidade da executante) no custo e nas séries
    python main.py cost embeddings [--model minilm mpnet e5 bge-m3 tfidf] [--clustering kmeans bertopic]  # padrão: os dois
                                   [--clusters 30] [--min-topic-size 30] [--topics N]
                                      # mapas 2D dos procedimentos (1 por modelo x agrupamento)
    python main.py impact process [--cost FOLDER]     # depois do cost; retoma a leitura do recebedor
    python main.py impact quality
    python main.py impact categories                  # refaz só a categoria de procedimentos.parquet
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

from trajectories.domains.clinical.pipeline import ClinicalPipeline
from trajectories.config.config import Config
from trajectories.config.rules import in_group_order
from trajectories.core.query.repository import TrajectoryRepository
from trajectories.domains.cost.build.drug_prices.price_table import write_public_prices
from trajectories.domains.cost.build.embeddings import (CLUSTERINGS, DEFAULT_CLUSTERINGS, DEFAULT_CLUSTERS,
                                                        DEFAULT_MIN_TOPIC_SIZE, DEFAULT_MODEL, EMBEDDING_MODELS,
                                                        TFIDF, write_procedure_embeddings)
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.impact.pipeline import ImpactPipeline

PACKAGE = Path(__file__).resolve().parent
PIPELINES = {"clinical": ClinicalPipeline, "cost": CostPipeline}
APPS = {"clinical": PACKAGE / "domains" / "clinical" / "interface" / "app.py",
        "cost": PACKAGE / "domains" / "cost" / "interface" / "app.py"}


def _config(a):
    kw = {}
    if a.base:
        kw["views_base"] = a.base
    if a.output:
        kw["output"] = a.output
    for arg, name in (("start", "start_date"), ("end", "end_date"), ("buckets", "n_buckets")):
        if getattr(a, arg, None) is not None:
            kw[name] = getattr(a, arg)
    return Config(a.processing, **kw)


def cmd_process(a):
    pipeline = PIPELINES[a.processing](_config(a))
    manifest = (pipeline.rebuild_patients() if a.patients_only
                else pipeline.run(force=a.force, clean_staging=a.clean_staging))
    n = f"n_{pipeline.cfg.items_name}"
    print(json.dumps({"n_pacientes": manifest["n_pacientes"], n: manifest[n],
                      "grupos": in_group_order(manifest["grupos"])}, indent=2, ensure_ascii=False))


def cmd_categories(a):
    cfg = _config(a)
    pipeline = ImpactPipeline(cfg) if a.processing == "impact" else PIPELINES[a.processing](cfg)
    _, counts = pipeline.write_categories()
    print(json.dumps({"linhas_por_categoria": {k or "(sem categoria)": int(v) for k, v in counts.items()}},
                     indent=2, ensure_ascii=False))


def cmd_inflation(a):
    pipeline = CostPipeline(_config(a))
    manifest = pipeline.write_inflation()
    table = pipeline.inflation
    first, last = table.iloc[0], table.iloc[-1]
    print(json.dumps({**manifest["inflacao"],
                      f"fator_{first['mes']:%Y-%m}": round(float(first["fator"]), 4),
                      f"fator_{last['mes']:%Y-%m}": round(float(last["fator"]), 4)}, indent=2, ensure_ascii=False))


def cmd_prices(a):
    cfg = _config(a)
    repo = TrajectoryRepository(cfg.output)
    manifest, cov = write_public_prices(repo.layout, repo.n_buckets, cfg.inflation_index, cfg.inflation_base_month,
                                        sources_only=a.sources_only, force_sources=a.force_sources)
    if cov is None:
        print(json.dumps(manifest["fontes"], indent=2, ensure_ascii=False))
    else:
        print(cov.to_string(index=False))


def cmd_impute(a):
    summary = CostPipeline(_config(a)).write_imputation(redo_quantities=a.redo_quantities)
    print(json.dumps({k: summary[k] for k in ("linhas_med_mat", "linhas_com_custo_imputado",
                                              "linhas_qtd_executante", "linhas_fracionadas_contadas_1",
                                              "codigos_fracionados", "custo_impu_corrigido_total",
                                              "fora_executante_sem_solicitacao", "aviso")},
                     indent=2, ensure_ascii=False))


def cmd_quality(a):
    repo = TrajectoryRepository(_config(a).output)
    q = repo.quality()
    print(f"Processing: {repo.folder}  ({repo.manifest['gerado_em']}, "
          f"rules {repo.manifest['config']['assinatura']})\n")
    print(pd.Series(q["contagens"], name="n").to_string())
    print("\nremoved columns:", json.dumps(q["colunas_removidas"], ensure_ascii=False) or "none")
    print("groups:", in_group_order(repo.manifest["grupos"]))


def cmd_embeddings(a):
    cfg = _config(a)
    repo = TrajectoryRepository(cfg.output)
    results = write_procedure_embeddings(repo.layout, repo.n_buckets, list(cfg.drg_cancers), a.model,
                                         a.clustering, a.clusters, a.min_topic_size, a.topics)
    for name, (_, info) in results.items():
        print(name, json.dumps({k: info[k] for k in ("n_codigos", "n_clusters", "n_sem_topico", "n_destoam")},
                               ensure_ascii=False))


def cmd_impact_process(a):
    manifest = ImpactPipeline(_config(a), cost_output=a.cost).run(clean_rows=a.clean_staging)
    print(json.dumps({k: manifest[k] for k in ("n_pacientes", "n_pacientes_internados", "n_internacoes", "anos")},
                     indent=2, ensure_ascii=False))


def cmd_impact_quality(a):
    folder = _config(a).output
    manifest = json.loads((folder / "manifesto.json").read_text(encoding="utf-8"))
    quality = json.loads((folder / "qualidade.json").read_text(encoding="utf-8"))
    print(f"Processing: {folder}  ({manifest['gerado_em']}, cost {manifest['custos']['assinatura']}, "
          f"rules {manifest['config']['assinatura']})\n")
    print(pd.Series(quality["contagens"], name="n").to_string())
    print("\nviews:", manifest["config"]["visoes"], "| cancers:", manifest["config"]["canceres"],
          "| years:", manifest["anos"])
    for view, span in manifest.get("periodo", {}).items():
        print(f"{view}: {span.get('primeiro_mes')} to {span.get('ultimo_mes')}")


def cmd_app(a):
    cfg = _config(a)
    env = dict(os.environ)
    env[cfg.spec.env] = str(TrajectoryRepository(cfg.output).folder)
    # Só localhost: os dados de pacientes não ficam expostos na rede (no servidor, use túnel SSH).
    # Sem file watching: no servidor o limite de inotify se esgota; o app já recarrega o código
    # alterado quando a página é atualizada (code_version em app.py).
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(APPS[a.processing]),
                              "--server.address", "localhost", "--server.fileWatcherType", "none"],
                             env=env))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base", help="folder with the downloaded views (default: detect)")
    common.add_argument("--output", help="processing folder (default: the one in .env or data/processamento/)")
    sub = ap.add_subparsers(dest="processing", required=True)

    for name, help_text in (("clinical", "requisitante -> clinical events"),
                            ("cost", "requisitante -> procedures and cost")):
        sp = sub.add_parser(name, help=help_text).add_subparsers(dest="cmd", required=True)

        p = sp.add_parser("process", parents=[common], help="builds/resumes the processing")
        p.add_argument("--start", default="2015-01-01")
        p.add_argument("--end", default="2025-12-31")
        p.add_argument("--buckets", type=int, default=16)
        p.add_argument("--force", action="store_true", help="deletes the output and reprocesses")
        p.add_argument("--clean-staging", action="store_true", help="deletes _staging at the end")
        p.add_argument("--patients-only", action="store_true",
                       help="rebuilds only patients and details from the saved rows (fast)")
        p.set_defaults(f=cmd_process)

        p = sp.add_parser("categories", parents=[common],
                          help="rewrites only the categoria column of the saved rows (fast)")
        p.set_defaults(f=cmd_categories)

        p = sp.add_parser("quality", parents=[common], help="processing report")
        p.set_defaults(f=cmd_quality)

        p = sp.add_parser("app", parents=[common], help="opens the query app (Streamlit)")
        p.set_defaults(f=cmd_app)

        if name == "cost":
            p = sp.add_parser("inflation", parents=[common],
                              help="rewrites only the inflation-corrected cost (custo) of the saved procedures, "
                                   "the patients' total and the series (fast)")
            p.set_defaults(f=cmd_inflation)

            p = sp.add_parser("prices", parents=[common],
                              help="public prices (CMED, TUSS, BPS) for each medicine and material code "
                                   "(needs poetry install --with prices); does not change the procedures")
            p.add_argument("--sources-only", action="store_true",
                           help="only downloads and normalizes the sources (precos_publicos/fontes/)")
            p.add_argument("--force-sources", action="store_true", help="rebuilds the sources from the downloads")
            p.set_defaults(f=cmd_prices)

            p = sp.add_parser("impute", parents=[common],
                              help="imputes the cost of medicines and materials (public price x executante "
                                   "quantity) into the saved procedures, patients and series; run after prices")
            p.add_argument("--redo-quantities", action="store_true",
                           help="reads the whole executante again (default: resumes, skipping ready months)")
            p.set_defaults(f=cmd_impute)

            p = sp.add_parser("embeddings", parents=[common],
                              help="procedure embeddings: clusters and 2D map (needs poetry install --with embeddings)")
            p.add_argument("--model", nargs="+", default=[DEFAULT_MODEL],
                           help=f"one or more: {', '.join([*EMBEDDING_MODELS, TFIDF])} or any "
                                "sentence-transformers model name")
            p.add_argument("--clustering", nargs="+", choices=CLUSTERINGS, default=list(DEFAULT_CLUSTERINGS),
                           help="kmeans (fixed number of clusters) and/or bertopic (finds the clusters); default: both")
            p.add_argument("--min-topic-size", type=int, default=DEFAULT_MIN_TOPIC_SIZE,
                           help="bertopic: smallest cluster")
            p.add_argument("--topics", type=int, default=None,
                           help="bertopic: merge clusters down to this number (default: as found)")
            p.add_argument("--clusters", type=int, default=DEFAULT_CLUSTERS, help="kmeans: number of clusters")
            p.set_defaults(f=cmd_embeddings)

    sp = sub.add_parser("impact", help="cost procedures -> provider impact (PP2)").add_subparsers(
        dest="cmd", required=True)
    p = sp.add_parser("process", parents=[common], help="rebuilds the impact processing from the cost one")
    p.add_argument("--cost", help="cost processing folder (default: the one in .env)")
    p.add_argument("--clean-staging", action="store_true",
                   help="deletes _linhas (the recebedor rows) at the end; the next run reads the view again")
    p.set_defaults(f=cmd_impact_process)
    p = sp.add_parser("categories", parents=[common],
                      help="rewrites only the categoria column of procedimentos.parquet (fast)")
    p.set_defaults(f=cmd_categories)
    p = sp.add_parser("quality", parents=[common], help="impact processing report")
    p.set_defaults(f=cmd_impact_quality)

    a = ap.parse_args(argv)
    a.f(a)
