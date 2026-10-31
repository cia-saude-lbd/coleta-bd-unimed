"""Processamento de trajetórias de pacientes — linha de comando (main.py).

    python main.py processar [--base PASTA] [--inicio AAAA-MM-DD] [--fim AAAA-MM-DD] [--forcar]
    python main.py processar --so-pacientes        # refaz só pacientes e detalhes (eventos mantidos)
    python main.py qualidade                       # o que foi descartado e grupos
    python main.py app                             # consulta (Streamlit): pacientes, coortes, Sankey
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

from ..config.config import Config
from ..consulta.repositorio import RepositorioTrajetorias
from ..pipeline import PipelineTrajetorias

APP = Path(__file__).resolve().parent / "app.py"


def _repo(a):
    return RepositorioTrajetorias(a.pasta or Config(**({"base_views": a.base} if a.base else {})).saida)


def cmd_processar(a):
    kw = dict(data_inicio=a.inicio, data_fim=a.fim, n_buckets=a.buckets)
    if a.base:
        kw["base_views"] = a.base
    if a.pasta:
        kw["saida"] = a.pasta
    pipeline = PipelineTrajetorias(Config(**kw))
    man = (pipeline.refazer_pacientes() if a.so_pacientes
           else pipeline.executar(forcar=a.forcar, limpar_staging=a.limpar_staging))
    print(json.dumps({k: man[k] for k in ("n_pacientes", "n_eventos", "grupos")},
                     indent=2, ensure_ascii=False))


def cmd_qualidade(a):
    repo = _repo(a)
    q = repo.qualidade()
    print(f"Processamento: {repo.pasta}  ({repo.manifesto['gerado_em']}, "
          f"regras {repo.manifesto['config']['assinatura']})\n")
    print(pd.Series(q["contagens"], name="n").to_string())
    print("\ncolunas removidas:", json.dumps(q["colunas_removidas"], ensure_ascii=False) or "nenhuma")
    print("grupos:", repo.manifesto["grupos"])


def cmd_app(a):
    env = dict(os.environ)
    env["TRAJETORIAS_PASTA"] = str(_repo(a).pasta)
    # só localhost: dados de pacientes não ficam expostos na rede (no servidor, use túnel SSH)
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(APP),
                              "--server.address", "localhost"], env=env))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument("--base", help="pasta com as views baixadas (padrão: detecta)")
    comum.add_argument("--pasta", help="pasta do processamento (padrão: saída da Config)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("processar", parents=[comum], help="constrói/retoma as trajetórias")
    p.add_argument("--inicio", default="2015-01-01")
    p.add_argument("--fim", default="2025-12-31")
    p.add_argument("--buckets", type=int, default=16)
    p.add_argument("--forcar", action="store_true", help="apaga a saída e reprocessa")
    p.add_argument("--limpar-staging", action="store_true", help="apaga _staging ao final")
    p.add_argument("--so-pacientes", action="store_true",
                   help="refaz só pacientes e detalhes a partir dos eventos já gravados (rápido)")
    p.set_defaults(f=cmd_processar)

    p = sub.add_parser("qualidade", parents=[comum], help="relatório do processamento")
    p.set_defaults(f=cmd_qualidade)

    p = sub.add_parser("app", parents=[comum], help="abre a consulta no Streamlit")
    p.set_defaults(f=cmd_app)

    a = ap.parse_args(argv)
    a.f(a)
