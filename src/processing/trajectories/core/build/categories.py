"""Categoria de cada item: o rótulo juntado nos 8 "grupos de grupos" da tarefa 2
(rules.LABEL_CATEGORIES). É a mesma nos três processamentos: eventos (clinical), procedimentos (cost) e
a tabela de procedimentos do impact.

Depende só do rótulo. Por isso dá para gravar (ou regravar) a coluna no que já foi processado sem ler
as views de novo (`main.py <processamento> categories`). O processamento completo também grava a coluna.
As categorias usadas ficam no manifesto.json, em `categorias_rotulo`."""
import json
import os

import pandas as pd

from trajectories.config.storage import ROWS_PER_BLOCK
from trajectories.core.log import log

COLUMN = "categoria"
MANIFEST_KEY = "categorias_rotulo"


def label_category(labels, categories):
    """Rótulos -> categoria. Um nome da lista casa o rótulo igual e o que começa com "<nome>:"
    ("consulta: oncologia" -> consulta, "outros: material" -> outros). Sem categoria: vazio."""
    to_category = {label: cat for cat, names in categories.items() for label in names}
    labels = pd.Series(labels).astype("string")
    lookup = {u: to_category.get(u, to_category.get(u.split(":", 1)[0].strip()))
              for u in labels.dropna().unique()}
    return labels.map(lookup).astype("string")


def add_category(items, categories):
    """Grava (ou refaz) a coluna `categoria`, logo depois de `rotulo`."""
    category = label_category(items["rotulo"], categories)
    items = items.drop(columns=COLUMN, errors="ignore")
    items.insert(items.columns.get_loc("rotulo") + 1, COLUMN, category.to_numpy())
    return items


def write_categories(paths, categories):
    """Refaz a coluna `categoria` em cada arquivo. Grava num temporário e só então troca: se cair no meio,
    o arquivo antigo continua inteiro. Devolve o nº de linhas por categoria (vazio = sem categoria)."""
    counts = pd.Series(dtype="int64")
    paths = [p for p in paths if p.exists()]
    for i, path in enumerate(paths, 1):
        items = add_category(pd.read_parquet(path), categories)
        tmp = path.with_name(path.name + ".tmp")
        items.to_parquet(tmp, index=False, row_group_size=ROWS_PER_BLOCK)
        os.replace(tmp, path)
        counts = counts.add(items[COLUMN].fillna("").value_counts(), fill_value=0)
        log(f"categories {i}/{len(paths)} ({path.name}): {len(items):,} rows")
    return counts.astype("int64").sort_values(ascending=False)


def manifest_categories(manifest):
    """As categorias gravadas no processamento (manifesto); processamento antigo: as do código."""
    from trajectories.config.rules import LABEL_CATEGORIES
    return manifest.get(MANIFEST_KEY) or LABEL_CATEGORIES


def saved_categories(cfg):
    """As categorias do código, como ficam gravadas no manifesto."""
    return json.loads(json.dumps(cfg.category_rules()[MANIFEST_KEY]))


def save_categories(manifest_path, cfg):
    """Registra no manifesto as categorias gravadas na coluna."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[MANIFEST_KEY] = saved_categories(cfg)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest
