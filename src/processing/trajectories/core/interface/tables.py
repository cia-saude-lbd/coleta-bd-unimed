"""Tabelas dos dois apps.
- Números no padrão brasileiro pelo pandas Styler: o valor continua numérico, e a ordenação também.
- Tabela paginada que ordena e filtra a tabela INTEIRA antes de cortar a página: a página 1 mostra
  as primeiras linhas da nova ordem. A seta do cabeçalho do st.dataframe não serve para isso: ela
  só ordena as linhas da página, e o Streamlit não avisa o Python do clique."""
from functools import partial

import pandas as pd
import streamlit as st

from trajectories.core.formatting import br_number, thousands

# nomes usados em `formats` ({coluna: nome}): 1234.5 -> "1.235", "R$ 1.234,50", "12,3%"; "preco" = reais com 4
# casas (preço de 1 mL ou 1 grama: R$ 0,0035)
NUMBER_FORMATS = {"inteiro": dict(decimals=0), "reais": dict(decimals=2, prefix="R$ "), "decimal": dict(decimals=2),
                  "pct": dict(decimals=1, suffix="%"), "preco": dict(decimals=4, prefix="R$ ")}
PAGE_SIZES = [10, 25, 50, 100]
ORIGINAL = "(ordem original)"
EVERY_COLUMN = "(todas as colunas)"
ORDERS = ["crescente", "decrescente"]


def styled(df, formats=None):
    """df com os números de `formats` no padrão brasileiro (só a exibição muda)."""
    fmt = {c: partial(br_number, **NUMBER_FORMATS[f]) for c, f in (formats or {}).items()
           if c in df and f in NUMBER_FORMATS}
    return df.style.format(fmt) if fmt else df


def _as_text(s):
    """Coluna como texto para o filtro (datas como aparecem na tabela)."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.strftime("%d/%m/%Y")
    return s.astype("string")


def sort_and_filter(df, key):
    """Controles acima da tabela: ordenar e filtrar valem para todas as linhas, não só a página.
    Devolve a tabela e o estado dos controles (para a paginação voltar à página 1 quando mudam)."""
    c1, c2, c3, c4 = st.columns([2, 1, 2, 3], vertical_alignment="bottom")
    by = c1.selectbox("Ordenar por", [ORIGINAL, *df.columns], key=f"ord::{key}",
                      help="Ordena TODAS as linhas (não só a página) e volta para a página 1.")
    order = c2.selectbox("Ordem", ORDERS, key=f"ordem::{key}", disabled=by == ORIGINAL)
    where = c3.selectbox("Filtrar na coluna", [EVERY_COLUMN, *df.columns], key=f"fcol::{key}")
    text = c4.text_input("Contém", key=f"ftxt::{key}", placeholder="ex.: C34, quimioterapia",
                         help="Mostra só as linhas em que a coluna contém este texto (sem diferenciar "
                              "maiúsculas). Ex.: coluna cid e texto C = CIDs de neoplasia maligna.").strip()
    if text:
        hit = pd.Series(False, index=df.index)
        for c in (df.columns if where == EVERY_COLUMN else [where]):
            hit |= _as_text(df[c]).str.contains(text, case=False, regex=False).fillna(False).astype(bool)
        df = df[hit]
    if by != ORIGINAL:
        ascending = order == "crescente"
        try:
            df = df.sort_values(by, ascending=ascending, na_position="last", kind="stable")
        except TypeError:                                   # coluna com tipos misturados: como texto
            df = df.sort_values(by, ascending=ascending, na_position="last", kind="stable",
                                key=lambda s: s.astype("string"))
    return df, (by, order, where, text)


def paged_table(df, key, columns, formats=None, noun="linhas"):
    """Ordena e filtra a tabela inteira e mostra uma página dela.
    columns(rows, formats) -> column_config (o do app); formats: {coluna: nome em NUMBER_FORMATS}."""
    tab, state = sort_and_filter(df, key)
    if tab.empty:
        st.info("Nenhuma linha com esse filtro.")
        return
    c1, c2, c3 = st.columns([1, 1, 3], vertical_alignment="bottom")
    size = c1.selectbox("Linhas por página", PAGE_SIZES, key=f"tam::{key}")
    n_pages = max(1, -(-len(tab) // size))
    # chave com o tamanho, a ordem e o filtro: quando mudam, volta para a página 1
    page = c2.number_input("Página", min_value=1, max_value=n_pages, value=1, step=1,
                           key=f"pag::{key}::{size}::{state}")
    first = (page - 1) * size
    total = f" (de {thousands(len(df))} no total)" if len(tab) < len(df) else ""
    c3.caption(f"{noun.capitalize()} {thousands(first + 1)}–{thousands(min(first + size, len(tab)))} de "
               f"{thousands(len(tab))}{total} · página {thousands(page)} de {thousands(n_pages)}. "
               "Para ordenar todas as linhas, use **Ordenar por**: a seta do cabeçalho ordena só esta página.")
    rows = tab.iloc[first:first + size]
    st.dataframe(styled(rows, formats), hide_index=True, width="stretch", column_config=columns(rows, formats))
