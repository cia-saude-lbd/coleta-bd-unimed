"""Log do processamento: uma linha com a hora, já gravada (flush) para o tail -f acompanhar."""
from datetime import datetime


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)
