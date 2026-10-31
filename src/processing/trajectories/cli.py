"""Patient processings — command line (main.py). Two processings:
  clinical  requisitante view -> clinical events       (TRAJETORIAS_PASTA)
  cost      requisitante view -> procedures and cost   (PROCEDIMENTOS_PASTA)

    python main.py clinical process [--base FOLDER] [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--force]
    python main.py clinical process --patients-only   # rebuilds only patients and details (rows kept)
    python main.py clinical quality                   # what was dropped, and the groups
    python main.py clinical app                       # query app (Streamlit)
    python main.py cost process [...]                 # same options as clinical
    python main.py cost quality
    python main.py cost app
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

from trajectories.clinical.pipeline import ClinicalPipeline
from trajectories.config.config import Config
from trajectories.config.rules import in_group_order
from trajectories.core.query.repository import TrajectoryRepository
from trajectories.cost.pipeline import CostPipeline

PACKAGE = Path(__file__).resolve().parent
PIPELINES = {"clinical": ClinicalPipeline, "cost": CostPipeline}
APPS = {"clinical": PACKAGE / "clinical" / "interface" / "app.py",
        "cost": PACKAGE / "cost" / "interface" / "app.py"}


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


def cmd_quality(a):
    repo = TrajectoryRepository(_config(a).output)
    q = repo.quality()
    print(f"Processing: {repo.folder}  ({repo.manifest['gerado_em']}, "
          f"rules {repo.manifest['config']['assinatura']})\n")
    print(pd.Series(q["contagens"], name="n").to_string())
    print("\nremoved columns:", json.dumps(q["colunas_removidas"], ensure_ascii=False) or "none")
    print("groups:", in_group_order(repo.manifest["grupos"]))


def cmd_app(a):
    cfg = _config(a)
    env = dict(os.environ)
    env[cfg.spec.env] = str(TrajectoryRepository(cfg.output).folder)
    # localhost only: patient data is not exposed on the network (on the server, use an SSH tunnel).
    # No file watching: on the server the inotify limit runs out; the app already reloads changed
    # code when the page is refreshed (code_version in app.py).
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

        p = sp.add_parser("quality", parents=[common], help="processing report")
        p.set_defaults(f=cmd_quality)

        p = sp.add_parser("app", parents=[common], help="opens the query app (Streamlit)")
        p.set_defaults(f=cmd_app)

    a = ap.parse_args(argv)
    a.f(a)
