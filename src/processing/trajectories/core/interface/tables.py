"""Tabelas dos dois apps.
- Números no padrão brasileiro pelo pandas Styler: o valor continua numérico, e a ordenação também.
- Tabelas longas do paciente vão INTEIRAS para o st.dataframe (ele rola e só desenha o que aparece):
  a ordenação pelo cabeçalho e a busca da própria tabela valem para todas as linhas. Paginar não
  serve, porque o st.dataframe só ordenaria a página mostrada. Acima, um filtro por coluna."""
from functools import partial

import pandas as pd
import streamlit as st

from trajectories.core.formatting import br_number, thousands

# nomes usados em `formats` ({coluna: nome}): 1234.5 -> "1.235", "R$ 1.234,50", "12,3%"
NUMBER_FORMATS = {"inteiro": dict(decimals=0), "reais": dict(decimals=2, prefix="R$ "),
                  "pct": dict(decimals=1, suffix="%")}
EVERY_COLUMN = "(todas as colunas)"
HEIGHT = 420               # altura da tabela longa (rola por dentro)

# O Styler só formata até este nº de células (o padrão do pandas, 262.144, corta pacientes com
# dezenas de milhares de procedimentos).
pd.set_option("styler.render.max_elements", 50_000_000)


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


def column_filter(df, key):
    """Filtro acima da tabela: só as linhas em que a coluna escolhida contém o texto."""
    c1, c2 = st.columns([1, 2], vertical_alignment="bottom")
    where = c1.selectbox("Filtrar na coluna", [EVERY_COLUMN, *df.columns], key=f"fcol::{key}")
    text = c2.text_input("Contém", key=f"ftxt::{key}", placeholder="ex.: C34, quimioterapia",
                         help="Mostra só as linhas em que a coluna contém este texto (sem diferenciar "
                              "maiúsculas). Ex.: coluna cid e texto C = CIDs de neoplasia maligna.").strip()
    if not text:
        return df
    hit = pd.Series(False, index=df.index)
    for c in (df.columns if where == EVERY_COLUMN else [where]):
        hit |= _as_text(df[c]).str.contains(text, case=False, regex=False).fillna(False).astype(bool)
    return df[hit]


def long_table(df, key, columns, formats=None, noun="linhas"):
    """A tabela inteira, com o filtro por coluna acima. columns(df, formats) -> column_config."""
    tab = column_filter(df, key)
    if tab.empty:
        st.info("Nenhuma linha com esse filtro.")
        return
    total = f" de {thousands(len(df))}" if len(tab) < len(df) else ""
    st.caption(f"{thousands(len(tab))}{total} {noun}. Clique no nome de uma coluna para ordenar (vale para "
               "todas as linhas); a lupa no canto da tabela busca um texto.")
    st.dataframe(styled(tab, formats), hide_index=True, width="stretch", height=HEIGHT,
                 column_config=columns(tab, formats))
