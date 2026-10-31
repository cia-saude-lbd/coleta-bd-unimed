"""Leitura dos dados LOCAIS (Parquet baixado do S3) — usado por todos os notebooks de análise.

Uso no notebook:
    import dados_locais as dl
    dl.BASE                      # pasta com as views (resolvida automaticamente)
    dl.inventario()              # o que foi baixado (linhas via metadados, sem carregar)
    dl.ler_view("pessoa")        # view inteira (pessoa / endereco / drg)
    dl.ler_janela("recebedor", "2025-01", "2025-06", columns=[...])
    dl.ler_comorbidades()        # view fatiada parte=NN/

Formatos no disco (gerados pelo UNLOAD — arquivos Parquet SEM extensão):
    <view>/competencia_mes=YYYY-MM/...   requisitante, recebedor, executante
    <view>/parte=NN/...                  comorbidades (id_pessoa % 8)
    <view>/...                           pessoa, endereco, drg (view inteira)
"""
import os
import unicodedata
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

VIEWS_UTIL = ("requisitante", "recebedor", "executante")
VIEWS_DIM = ("pessoa", "endereco", "drg")
VIEW_FATIADA = "comorbidades"
TODAS = VIEWS_UTIL + VIEWS_DIM + (VIEW_FATIADA,)

# Regra de Ouro: valores de preenchimento que NAO sao dado real.
SENT_TEXTO = {"NAO INFORMADO", "NAO SE APLICA"}
SENT_DATA_PREFIXO = "1900-01-01"
SENT_COD = {"NI", "NA", "-1", "-2"}

# Raiz do repositorio: este arquivo fica em <repo>/src/analysis/.
RAIZ = Path(__file__).resolve().parents[2]
# Pasta onde os notebooks gravam CSV/relatorios.
SAIDA = RAIZ / "data" / "analise"


def _tem_views(p):
    return p.exists() and any((p / v).exists() for v in TODAS)


def resolver_base():
    """Pasta que contem as views. Ordem: VIEWS_BASE/DATA_DIR (env) -> servidor ->
    <repo>/data -> repo irmao -> amostra local."""
    cands = [os.getenv("VIEWS_BASE"), os.getenv("DATA_DIR"),
             "/data/predicao-custo/views",
             RAIZ / "data",
             RAIZ.parent / "unimed-cia-saude" / "data",
             RAIZ / "data" / "amostra" / "lim_10000"]
    for c in cands:
        if c and _tem_views(Path(c).expanduser()):
            return Path(c).expanduser().resolve()
    return (RAIZ / "data").resolve()


BASE = resolver_base()


def set_base(caminho):
    """Troca a pasta das views (ex.: dl.set_base('/data/predicao-custo/views'))."""
    global BASE
    BASE = Path(caminho).expanduser().resolve()
    return BASE


def raiz_repo():
    return RAIZ


def pasta_saida():
    """Pasta onde gravar CSV/relatórios: data/analise/. Rodando sobre a AMOSTRA,
    grava em data/analise/amostra/ para nunca sobrescrever resultados reais."""
    p = SAIDA / "amostra" if "amostra" in BASE.parts else SAIDA
    p.mkdir(parents=True, exist_ok=True)
    return p


def saida(nome):
    """Caminho de saída para um arquivo (ver pasta_saida)."""
    return pasta_saida() / nome


# ------------------------------------------------------------------ estrutura
def _subpastas(view, prefixo):
    base = BASE / view
    if not base.exists():
        return []
    return sorted(p.name.split("=", 1)[1]
                  for p in base.glob(f"{prefixo}=*") if p.is_dir())


def meses(view):
    """'YYYY-MM' baixados em <view>/competencia_mes=*/."""
    return _subpastas(view, "competencia_mes")


def partes(view=VIEW_FATIADA):
    """Fatias 'NN' baixadas em <view>/parte=*/."""
    return _subpastas(view, "parte")


def arquivos(pasta):
    """Arquivos (Parquet sem extensao) sob uma pasta, recursivo."""
    pasta = Path(pasta)
    return sorted(p for p in pasta.rglob("*") if p.is_file()) if pasta.exists() else []


def _linhas(arqs):
    """Soma de linhas lida dos METADADOS do Parquet (nao carrega os dados)."""
    total = 0
    for f in arqs:
        try:
            total += pq.ParquetFile(f).metadata.num_rows
        except Exception:
            return None
    return total


def tipo_view(view):
    if meses(view):
        return "particionada (competencia_mes)"
    if partes(view):
        return "fatiada (parte)"
    return "inteira" if (BASE / view).exists() else "AUSENTE"


def inventario():
    """Uma linha por view: tipo, partições, arquivos, MB e nº de linhas (metadados)."""
    linhas = []
    for v in TODAS:
        arqs = arquivos(BASE / v)
        subs = meses(v) or partes(v)
        linhas.append({
            "view": v,
            "tipo": tipo_view(v),
            "particoes": len(subs),
            "primeira": subs[0] if subs else "",
            "ultima": subs[-1] if subs else "",
            "arquivos": len(arqs),
            "MB": round(sum(f.stat().st_size for f in arqs) / 1e6, 1),
            "linhas": _linhas(arqs) if arqs else 0,
        })
    return pd.DataFrame(linhas).set_index("view")


def linhas_por_particao(view):
    """Linhas/arquivos/MB por mês ou fatia. Marca partições vazias e capadas (=10.000)."""
    prefixo = "competencia_mes" if meses(view) else "parte"
    out = []
    for s in _subpastas(view, prefixo):
        arqs = arquivos(BASE / view / f"{prefixo}={s}")
        n = _linhas(arqs)
        out.append({"particao": s, "arquivos": len(arqs),
                    "MB": round(sum(f.stat().st_size for f in arqs) / 1e6, 2),
                    "linhas": n,
                    "alerta": ("VAZIA" if n == 0 else
                               "CAPADA? (=10.000)" if n == 10_000 else "")})
    return pd.DataFrame(out)


def schema(view):
    """Colunas e tipos do primeiro arquivo da view."""
    arqs = arquivos(BASE / view)
    if not arqs:
        return None
    s = pq.read_schema(arqs[0])
    return pd.DataFrame({"coluna": s.names, "tipo": [str(t) for t in s.types]})


def amostra(view, n=5):
    """n primeiras linhas de UM arquivo da view (leve)."""
    arqs = arquivos(BASE / view)
    return pd.read_parquet(arqs[0]).head(n) if arqs else None


# ------------------------------------------------------------------ leitura
def ler_view(view, columns=None):
    """View SEM partição (pessoa/endereco/drg): lê a pasta inteira."""
    pasta = BASE / view
    if not pasta.exists():
        raise FileNotFoundError(f"Pasta nao encontrada: {pasta}")
    return pd.read_parquet(pasta, columns=columns)


def ler_competencia(view, ym, columns=None):
    """Um mês de uma view de utilização (competencia_mes=YYYY-MM)."""
    pasta = BASE / view / f"competencia_mes={ym}"
    if not pasta.exists():
        raise FileNotFoundError(f"Pasta nao encontrada: {pasta}")
    return pd.read_parquet(pasta, columns=columns)


def ler_janela(view, inicio, fim, columns=None):
    """Meses [inicio, fim] ('YYYY-MM') de uma view de utilização, concatenados.
    Devolve None se não houver mês na janela."""
    ms = [m for m in meses(view) if inicio <= m <= fim]
    if not ms:
        return None
    return pd.concat([ler_competencia(view, m, columns) for m in ms],
                     ignore_index=True)


def ler_comorbidades(columns=None, partes_=None):
    """View 'comorbidades', fatiada em parte=NN/. partes_=['00','01'] limita as fatias."""
    base = BASE / VIEW_FATIADA
    if not base.exists():
        raise FileNotFoundError(f"Pasta nao encontrada: {base}")
    ps = partes_ if partes_ is not None else partes()
    if not ps:
        return pd.read_parquet(base, columns=columns)
    dfs = [pd.read_parquet(base / f"parte={k}", columns=columns)
           for k in ps if (base / f"parte={k}").exists()]
    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


# ------------------------------------------------------------------ utilidades
def ints(serie):
    """Série -> inteiros (descarta o que não converte). Use para comparar chaves
    entre views, que às vezes vêm como float/str (ex.: id_pessoa em endereco)."""
    return pd.to_numeric(serie, errors="coerce").dropna().astype("int64")


def norm_txt(serie):
    """Texto MAIÚSCULO e sem acento (para casar padrões de forma estável)."""
    t = pd.Series(serie).astype("string").fillna("").str.upper()
    return t.map(lambda x: "".join(ch for ch in unicodedata.normalize("NFD", x)
                                   if unicodedata.category(ch) != "Mn"))


def pct(x):
    return round(float(x) * 100, 2)
