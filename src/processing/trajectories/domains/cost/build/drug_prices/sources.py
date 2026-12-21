"""Preços públicos de medicamentos e materiais. Na view, esses itens vêm sem valor (-1), e a Unimed ainda não
passou os preços. Este módulo baixa as fontes públicas e as deixa num formato só (fontes/*.parquet), para
matching.py ligar cada código da base a um preço pela descrição.

As fontes:
- **CMED/Anvisa** (lista de preços de medicamentos, jun/2025): o teto de preço de cada apresentação
  registrada. Guardamos o PF (preço fábrica) e o PMC (preço máximo ao consumidor), os dois com o ICMS de
  Minas Gerais (ICMS). O PMC não existe para os de uso restrito a hospital; o PF existe sempre. Junho de
  2025 é o último mês dos dados (e está dentro de config/ipca_mensal.csv).
- **TUSS 20 da ANS** (terminologia de medicamentos): código TUSS -> registro na Anvisa. Os códigos de
  medicamento da base que são da TUSS 20 ligam direto à CMED pelo registro, sem depender do nome.
  Cuidado: os códigos próprios da Unimed (ex.: 905xxxxx dos materiais) usam a mesma faixa de números; por
  isso matching.py confere a descrição antes de usar o código.
- **BPS do Ministério da Saúde** (Banco de Preços em Saúde, compras de 2023 e 2024): preço unitário pago
  em compras públicas, com a descrição do catálogo CATMAT. É a fonte dos materiais (seringa, agulha, luva,
  sonda...) e dos medicamentos que a CMED não tem (dietas, suplementos). São preços de compra pública:
  mais baixos que os da CMED, que são tetos.

Os arquivos brutos ficam em _downloads/ (a TUSS vem num zip de ~420 MB, por causa dos PDFs). Se o
servidor não tiver internet, rode `main.py cost prices --sources-only` numa máquina com internet e
copie a pasta fontes/ para <custos>/precos_publicos/fontes/."""
import json
import re
import shutil
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd

from trajectories.core.log import log

# Fontes. Para atualizar, troque a URL e o mês (o mês é o dos preços: entra na correção pela inflação).
CMED_URL = ("https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos/arquivos/"
            "xls_conformidade_site_20250606_101458300.xls/@@download/file")
CMED_MONTH = "2025-06"
TUSS_URL = "https://www.ans.gov.br/arquivos/extras/tiss/Padrao_TISS_Representacao_de_Conceitos_em_Saude_202611.zip"
BPS_URL = ("https://www.gov.br/saude/pt-br/acesso-a-informacao/banco-de-precos/bases-anuais-compiladas/"
           "registro-de-compras-compilados-ano-base-2023-2024/@@download/file")
ICMS = "18 %"                     # ICMS de Minas Gerais: a coluna "PF 18 %" e "PMC 18 %" da CMED

SOURCE_FILES = {"cmed": "cmed.parquet", "tuss20": "tuss20.parquet", "bps": "bps.parquet"}
MANIFEST = "manifesto.json"
USER_AGENT = "Mozilla/5.0 (compatible; coleta-precos-publicos)"


def download(url, path):
    """Baixa `url` em `path` (pula se já existe). Os sites do gov.br recusam pedidos sem User-Agent."""
    path = Path(path)
    if path.exists() and path.stat().st_size > 0:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    log(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = path.with_name(path.name + ".tmp")
    with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as out:
        shutil.copyfileobj(resp, out)
    tmp.replace(path)
    return path


def _sheet(path, sheet, min_filled):
    """Lê uma aba cujo cabeçalho não está na 1ª linha: o cabeçalho é a 1ª linha com `min_filled` células."""
    raw = pd.read_excel(path, sheet_name=sheet, header=None, dtype=str)
    head = next(i for i in range(min(80, len(raw))) if raw.iloc[i].notna().sum() >= min_filled)
    df = raw.iloc[head + 1:].copy()
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in raw.iloc[head]]
    return df.dropna(how="all").reset_index(drop=True)


def _money(s):
    """'1.234,56' ou '1234.56' -> float."""
    s = s.astype("string").str.strip()
    br = s.str.contains(",", na=False)
    s = s.where(~br, s.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return pd.to_numeric(s, errors="coerce")


def _col(df, *starts):
    """A coluna cujo nome começa com um dos textos (os nomes da CMED mudam um pouco de ano para ano)."""
    for start in starts:
        for c in df.columns:
            if c.upper().startswith(start.upper()):
                return df[c]
    raise KeyError(f"column {starts} not found in {list(df.columns)[:20]}...")


def load_cmed(path, month=CMED_MONTH):
    """Lista da CMED -> 1 linha por apresentação: registro, substancia, produto, apresentacao, laboratorio,
    restricao_hospitalar, preco_pf e preco_pmc (R$ por embalagem, com o ICMS de MG) e mes_preco."""
    df = _sheet(path, 0 if str(path).endswith(".xls") else 1, 20)
    if "REGISTRO" not in df.columns:                       # a planilha nova tem uma aba de capa antes
        df = _sheet(path, 1, 20)
    out = pd.DataFrame({
        "registro": _col(df, "REGISTRO").astype("string").str.strip(),
        "substancia": _col(df, "SUBST").astype("string").str.strip(),
        "produto": _col(df, "PRODUTO").astype("string").str.strip(),
        "apresentacao": _col(df, "APRESENTA").astype("string").str.strip(),
        "laboratorio": _col(df, "LABORAT").astype("string").str.strip(),
        "restricao_hospitalar": _col(df, "RESTRI").astype("string").str.upper().str.startswith("S"),
        "preco_pf": _money(_col(df, f"PF {ICMS}")),
        "preco_pmc": _money(_col(df, f"PMC {ICMS}")),
        "mes_preco": month,
    })
    return out[out["preco_pf"] > 0].reset_index(drop=True)


def load_tuss20(zip_path):
    """TUSS 20 (dentro do zip da ANS) -> codigo, termo, apresentacao, registro (o mesmo da CMED)."""
    with zipfile.ZipFile(zip_path) as z:
        name = next(n for n in z.namelist() if re.search(r"TUSS 20.*\.xlsx$", n) and "~$" not in n)
        with z.open(name) as f:
            df = _sheet(f, 1, 4)
    return pd.DataFrame({
        "codigo": _col(df, "Código do Termo", "Codigo do Termo").astype("string").str.strip(),
        "termo": _col(df, "Termo").astype("string").str.strip(),
        "apresentacao": _col(df, "Apresenta").astype("string").str.strip(),
        "registro": _col(df, "REGISTRO").astype("string").str.strip(),
    }).dropna(subset=["codigo"]).drop_duplicates("codigo").reset_index(drop=True)


def load_bps(path):
    """BPS (uma aba por ano) -> 1 linha por compra: codigo_catmat, descricao, unidade, preco_unitario e
    mes_preco (o mês da compra)."""
    frames = []
    for sheet in pd.ExcelFile(path).sheet_names:
        df = _sheet(path, sheet, 10)
        frames.append(pd.DataFrame({
            "codigo_catmat": _col(df, "Código BR", "Codigo BR").astype("string").str.strip(),
            "descricao": _col(df, "Descrição CATMAT", "Descricao CATMAT").astype("string").str.strip(),
            "unidade": _col(df, "Unidade Fornecimento").astype("string").str.strip().str.upper(),
            "preco_unitario": _money(_col(df, "Preço Unitário", "Preco Unitario")),
            "mes_preco": pd.to_datetime(_col(df, "Compra"), errors="coerce").dt.strftime("%Y-%m"),
        }))
    out = pd.concat(frames, ignore_index=True)
    return out[(out["preco_unitario"] > 0) & out["mes_preco"].notna()].reset_index(drop=True)


class PublicPriceSources:
    """Baixa as fontes em <pasta>/_downloads/ e grava o formato único em <pasta>/fontes/."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.downloads = self.folder / "_downloads"
        self.sources = self.folder / "fontes"

    def path(self, name):
        return self.sources / SOURCE_FILES[name]

    def ready(self):
        return all(self.path(n).exists() for n in SOURCE_FILES)

    def build(self, force=False):
        self.sources.mkdir(parents=True, exist_ok=True)
        steps = {
            "cmed": (CMED_URL, "cmed.xls", lambda p: load_cmed(p, CMED_MONTH)),
            "tuss20": (TUSS_URL, "tuss.zip", load_tuss20),
            "bps": (BPS_URL, "bps.xlsx", load_bps),
        }
        info = {}
        for name, (url, file, loader) in steps.items():
            if self.path(name).exists() and not force:
                info[name] = {"url": url, "linhas": len(pd.read_parquet(self.path(name)))}
                continue
            table = loader(download(url, self.downloads / file))
            table.to_parquet(self.path(name), index=False)
            info[name] = {"url": url, "linhas": len(table)}
            log(f"source {name}: {len(table):,} rows")
        info["cmed"]["mes_preco"] = CMED_MONTH
        info["cmed"]["icms"] = ICMS
        manifest = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "fontes": info}
        (self.sources / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return manifest

    def load(self):
        return {n: pd.read_parquet(self.path(n)) for n in SOURCE_FILES}
