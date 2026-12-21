"""`main.py cost prices`: a tabela de preços públicos de medicamentos e materiais.
Lê os códigos dos procedimentos já gravados do custo (não lê as views), liga cada um a um preço
(matching.py) e grava <custos>/precos_publicos/precos_por_codigo.parquet, 1 linha por código, com o
manifesto da cobertura. Ainda não mexe no `custo` dos procedimentos: é a tabela que a imputação vai usar."""
import json
from datetime import datetime

import pandas as pd

from trajectories.core.log import log
from trajectories.domains.cost.build.drug_prices.matching import PRICE_COLUMN, DrugPriceMatcher
from trajectories.domains.cost.build.drug_prices.sources import PublicPriceSources

ITEM_TYPES = ("MEDICAMENTO", "MATERIAL")
PRICES_FOLDER = "precos_publicos"
OUTPUT = "precos_por_codigo.parquet"


def item_codes(layout, n_buckets):
    """Os códigos de medicamento e material dos procedimentos gravados, com a descrição mais comum e o nº de
    itens (linhas) de cada um."""
    parts = []
    for b in range(n_buckets):
        path = layout.items_bucket(b)
        if not path.exists():
            continue
        items = pd.read_parquet(path, columns=["cod_prod_med", "procedimento", "tipo"],
                                filters=[("tipo", "in", list(ITEM_TYPES))])
        parts.append(items.value_counts(dropna=False).rename("n_itens").reset_index())
    if not parts:
        return pd.DataFrame(columns=["cod_prod_med", "procedimento", "tipo", "n_itens"])
    counts = (pd.concat(parts).groupby(["cod_prod_med", "procedimento", "tipo"], dropna=False)["n_itens"]
              .sum().reset_index().sort_values("n_itens", ascending=False))
    total = counts.groupby(["cod_prod_med", "tipo"], dropna=False)["n_itens"].transform("sum")
    counts = counts.drop_duplicates(["cod_prod_med", "tipo"]).assign(n_itens=total)  # a descrição mais comum
    return counts.reset_index(drop=True)


def coverage(prices):
    """Quanto dos itens (linhas) ganhou preço, por tipo e por fonte."""
    p = prices.assign(fonte=prices["fonte"].fillna("sem preço"))
    by = p.groupby(["tipo", "fonte"]).agg(n_codigos=("cod_prod_med", "size"), n_itens=("n_itens", "sum"))
    by["pct_itens_do_tipo"] = (100 * by["n_itens"] / by.groupby(level=0)["n_itens"].transform("sum")).round(1)
    return by.reset_index()


def write_public_prices(layout, n_buckets, inflation_index, base_month, sources_only=False, force_sources=False):
    """`main.py cost prices`: baixa/organiza as fontes em <custos>/precos_publicos/fontes/ e, a não ser com
    sources_only, grava precos_por_codigo.parquet e o manifesto com a cobertura. Não mexe nos procedimentos."""
    folder = layout.root / PRICES_FOLDER
    sources = PublicPriceSources(folder)
    info = sources.build(force=force_sources)
    if sources_only:
        return info, None
    codes = item_codes(layout, n_buckets)
    log(f"prices: {len(codes):,} codes of medicines and materials ({int(codes['n_itens'].sum()):,} items)")
    prices = DrugPriceMatcher(sources.load(), inflation_index, base_month).match(codes)
    prices.to_parquet(folder / OUTPUT, index=False)
    cov = coverage(prices)
    manifest = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "fontes": info["fontes"],
                "preco_cmed": PRICE_COLUMN, "inflacao": {"indice": inflation_index, "mes_base": base_month},
                "cobertura": cov.to_dict(orient="records")}
    (folder / "manifesto.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest, cov
