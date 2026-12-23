"""Imputação do custo de medicamento e material (`main.py cost impute`, depois de `cost prices`). Nos
procedimentos (requisitante), essas linhas vêm sem valor (-1). Cada uma ganha:

    custo_impu_med_mat = preco_tabela do código (precos_publicos/precos_por_codigo.parquet) × quantidade

na escala do `custo_tabela` (jan/2015), e o `custo` passa a ser (custo_tabela + custo_impu_med_mat) × fator
do mês (inflation.py): entra no total do mês do paciente.

A quantidade usada fica em `qtd_impu_med_mat` (em todo medicamento e material sem valor na view, com ou sem
preço) e `qtd_veio_da_executante` diz de onde veio. Ela é a da executante (quantities.py), pelo item =
solicitação + código:
- o item liga (id_solic > 0 e achado na executante): qtd_veio_da_executante = True, quantidade = a soma da
  executante (estorno com o sinal), dividida entre as linhas do requisitante do mesmo item (para não
  contar o item mais de uma vez);
- não liga (o requisitante sem solicitação, ~0,7%): qtd_veio_da_executante = False, quantidade = 1, sem estimar.
  Nos itens cobrados por mL ("(CADA 1 MILILITRO)") isso fica bem abaixo do real;
- o código cobrado EM FRAÇÃO (decisão: contar 1, sem converter): o preço é o de 1 frasco, bisnaga ou
  frasco-ampola, mas a executante cobra esses produtos em mL, gota, UI, grama ou dose (AMINOVEN 500 mL vem
  com 500; insulina 10 mL, com 6 a 22 UI por linha). Multiplicar daria 500 frascos. Só para códigos com o
  preço por unidade (medida "UNIDADE"), o código é fracionado quando:
    * é em UI (insulina, heparina...): sempre;
    * tem conteúdo (>= 5 mL ou >= 10 g) e a quantidade mediana por linha na executante é >= 5
      (quantities.FRACTION_QTY): lactulona 120 mL, rocurônio 5 mL, pomada 60 g. O soro de 100 mL (mediana
      2) segue pela quantidade. Efeito colateral, sempre para menos: ampolas de 10 mL com mediana >= 5 e
      os produtos em UI de dose única (Benzetacil, ocitocina) também contam 1;
    * tem "(CADA ...)" numa unidade que a leitura não converte ("(CADA 1 DOSE)", "(CADA 1 MILIGRAMA)": o
      preço ficou o do frasco) e a mediana é >= 5.
  Aí a quantidade da executante é ignorada: qtd_veio_da_executante = False, quantidade = 1 (subestima, mas não
  explode). A lista sai no manifesto (lista_codigos_fracionados);
- o código sem preço público: custo_impu_med_mat vazio (o item continua sem valor).
Só medicamento e material sem valor na view; nenhum outro tipo é mexido.

FORA do custo (só contado no manifesto): as linhas da executante SEM solicitação (~0,8%), para não
duplicar o consumo que talvez já esteja no requisitante; e os itens da executante com solicitação que
não estão no requisitante (medido: praticamente nenhum)."""
import re

import pandas as pd

from trajectories.domains.cost.build.drug_prices.parsing import VOLUME_RE, normalize
from trajectories.domains.cost.build.drug_prices.price_table import OUTPUT, PRICES_FOLDER
from trajectories.domains.cost.build.drug_prices.quantities import ITEM_TYPES, KEY
from trajectories.domains.cost.build.inflation import (FROM_EXECUTANTE, IMPUTED, IMPUTED_QTY, TABLE_PRICE,
                                                       month_factor)

IMPUTATION_KEY = "imputacao_med_mat"  # no manifesto do processamento: o resumo da imputação (o app lê)
PRICE_KEY = ["cod_prod_med", "tipo"]
MIN_ML = 5                            # a partir daí o frasco pode ser cobrado em fração (mL, gota)
MIN_G = 10                             # a partir daí a bisnaga/pote pode ser cobrada em fração (grama)
GRAMS_RE = re.compile(r"(?:\bX|\b(?:TB|BG|BISNAGAS?|POTE|FR))\s*(\d+(?:\.\d+)?)\s*G\b")
UI_RE = re.compile(r"\bUI\b")
EACH_RE = re.compile(r"\(\s*CADA\s+[\d.]*\s*([A-Z]+)")
UNLINKED_WARNING = ("ATENÇÃO: as linhas da executante SEM solicitação (id_solic <= 0) ficam FORA do custo, "
                    "para não duplicar o que talvez já esteja no requisitante. É pouco em %, mas é muito valor "
                    "numa base deste tamanho. Ver `fora_executante_sem_solicitacao`.")


def load_prices(root):
    """A tabela de preços (só os códigos com preço): cod_prod_med, tipo, procedimento, medida, preco_tabela.
    Sem a tabela: rode `cost prices` antes."""
    path = root / PRICES_FOLDER / OUTPUT
    if not path.exists():
        raise RuntimeError(f"No public price table in {path}: run `main.py cost prices` first.")
    p = pd.read_parquet(path, columns=[*PRICE_KEY, "procedimento", "medida", "preco_tabela"])
    p = p.dropna(subset=["preco_tabela"]).astype({"cod_prod_med": "string", "tipo": "string"})
    return p.drop_duplicates(PRICE_KEY).reset_index(drop=True)


def price_series(table):
    return table.set_index(PRICE_KEY)["preco_tabela"]


def content(text):
    """O que permite cobrar o item em fração, pela descrição: "UI", "500 ML", "60 G", ou "CADA <unidade>"
    quando a descrição diz "(CADA n <unidade>)"; None se nada (ampola pequena, comprimido, "(CADA 2
    UNIDADES)")."""
    t = normalize(text)
    each = EACH_RE.search(t)
    if each:
        return None if each.group(1).startswith("UNIDADE") else f"CADA {each.group(1)}"
    if UI_RE.search(t):
        return "UI"
    vol = VOLUME_RE.findall(t)
    if vol:
        ml = float(vol[-1][0]) * (1000 if vol[-1][1] == "L" else 1)
        if ml >= MIN_ML:
            return f"{ml:g} ML"
    grams = GRAMS_RE.findall(t)
    if grams and float(grams[-1]) >= MIN_G:
        return f"{float(grams[-1]):g} G"
    return None


def fractional_codes(table, per_code):
    """Os códigos com preço cobrados em fração (as regras no docstring do módulo). per_code:
    QuantityStore.per_code() (linhas com quantidade > 0 e quantas com FRACTION_QTY ou mais, por código)."""
    t = table[table["medida"].astype("string").str.endswith("UNIDADE").fillna(False)]
    t = t.assign(conteudo=t["procedimento"].map(content)).dropna(subset=["conteudo"])
    pc = per_code.astype({"cod_prod_med": "string", "tipo": "string"})
    t = t.merge(pc, on=PRICE_KEY, how="left").fillna({"n_linhas": 0, "n_linhas_qtd_alta": 0})
    high = (t["n_linhas"] > 0) & (t["n_linhas_qtd_alta"] >= t["n_linhas"] / 2)
    t = t[t["conteudo"].eq("UI") | high]
    t = t.assign(n_linhas=t["n_linhas"].astype("int64"),
                 pct_linhas_qtd_alta=(100 * t["n_linhas_qtd_alta"] / t["n_linhas"].where(t["n_linhas"] > 0)).round(1))
    return t[[*PRICE_KEY, "procedimento", "medida", "conteudo", "n_linhas", "pct_linhas_qtd_alta"]] \
        .sort_values("n_linhas", ascending=False).reset_index(drop=True)


def impute(items, prices, quantities, fractional=None):
    """Procedimentos de 1 bucket -> com custo_impu_med_mat, qtd_impu_med_mat e qtd_veio_da_executante
    preenchidos (o `custo` não é refeito aqui: add_inflation). prices: price_series(load_prices()); quantities:
    QuantityStore.bucket(b); fractional: fractional_codes() (esses contam 1, com qtd_veio_da_executante = False)."""
    kind = items["tipo"].astype("string").str.upper()
    empty = items[TABLE_PRICE].isna() if TABLE_PRICE in items.columns else items["custo"].isna()
    target = (kind.isin(ITEM_TYPES).fillna(False) & empty).to_numpy(dtype=bool)
    m = pd.DataFrame({"id_solic": items["id_solic"].astype("Int64").to_numpy()[target],
                      "cod_prod_med": items["cod_prod_med"].astype("string").to_numpy()[target],
                      "tipo": kind.to_numpy()[target]})
    m = m.astype({"id_solic": "Int64", "cod_prod_med": "string", "tipo": "string"})
    n_req = m[m["id_solic"].notna()].groupby(KEY).size().rename("n_req")
    q = quantities.astype({"id_solic": "Int64", "cod_prod_med": "string"}).set_index(KEY)["qtd"]
    m = m.join(n_req, on=KEY).join(q, on=KEY).join(prices, on=PRICE_KEY)
    linked = m["id_solic"].notna() & m["qtd"].notna()
    if fractional is not None and len(fractional):
        frac = pd.MultiIndex.from_frame(fractional[PRICE_KEY].astype("string"))
        linked &= ~pd.MultiIndex.from_frame(m[PRICE_KEY]).isin(frac)
    linked = linked.to_numpy(dtype=bool)
    qty = (m["qtd"] / m["n_req"]).where(linked, 1.0)

    items = items.copy()
    rows = target.nonzero()[0]
    imputed = pd.Series(float("nan"), index=items.index, dtype="float64")
    imputed.iloc[rows] = (m["preco_tabela"] * qty).to_numpy(dtype="float64")
    quantity = pd.Series(float("nan"), index=items.index, dtype="float64")
    quantity.iloc[rows] = qty.to_numpy(dtype="float64")
    flag = pd.Series(pd.NA, index=items.index, dtype="boolean")
    flag.iloc[rows] = linked
    items[IMPUTED] = imputed
    items[IMPUTED_QTY] = quantity
    items[FROM_EXECUTANTE] = flag
    return items


def lines_with_codes(items, codes):
    """Quantas linhas dos procedimentos têm um dos códigos (cod_prod_med + tipo) de `codes`."""
    if codes is None or not len(codes):
        return 0
    keys = pd.MultiIndex.from_frame(codes[PRICE_KEY].astype("string"))
    own = pd.MultiIndex.from_arrays([items["cod_prod_med"].astype("string"), items["tipo"].astype("string").str.upper()])
    return int(own.isin(keys).sum())


def coverage(items, inflation):
    """Por tipo, ano e ligação (já com add_inflation): linhas, com preço e o custo imputado (de tabela e
    corrigido). Pode rodar por bucket e ser somado."""
    target = items[FROM_EXECUTANTE].notna().to_numpy(dtype=bool)
    d = items.loc[target, ["tipo", "data", IMPUTED, FROM_EXECUTANTE]]
    if d.empty:
        return pd.DataFrame(columns=["tipo", "ano", FROM_EXECUTANTE, "linhas", "linhas_com_preco",
                                     "custo_impu_tabela", "custo_impu_corrigido"])
    d = d.assign(ano=d["data"].dt.year, corrigido=d[IMPUTED] * month_factor(d["data"], inflation),
                 com_preco=d[IMPUTED].notna())
    return (d.groupby(["tipo", "ano", FROM_EXECUTANTE])
            .agg(linhas=("com_preco", "size"), linhas_com_preco=("com_preco", "sum"),
                 custo_impu_tabela=(IMPUTED, "sum"), custo_impu_corrigido=("corrigido", "sum"))
            .reset_index())


def executante_only(items, prices, quantities):
    """Os itens da executante com solicitação que não estão no requisitante (não entram no custo): por tipo,
    os itens, as linhas, a quantidade e quanto custariam (preço de tabela × quantidade)."""
    kind = items["tipo"].astype("string").str.upper()
    med = kind.isin(ITEM_TYPES).fillna(False).to_numpy(dtype=bool)
    req = pd.MultiIndex.from_arrays([items["id_solic"].astype("Int64").to_numpy()[med],
                                     items["cod_prod_med"].astype("string").to_numpy()[med]])
    q = quantities.astype({"id_solic": "Int64", "cod_prod_med": "string", "tipo": "string"})
    only = q[~pd.MultiIndex.from_frame(q[KEY]).isin(req)]
    only = only.join(prices, on=PRICE_KEY)
    return (only.assign(valor=only["preco_tabela"] * only["qtd"])
            .groupby("tipo").agg(itens=("qtd", "size"), linhas=("n_linhas", "sum"), qtd=("qtd", "sum"),
                                 custo_tabela_que_teria=("valor", "sum"))
            .reset_index())


def unlinked_summary(unlinked, prices, inflation):
    """As linhas da executante sem solicitação (fora do custo), por tipo e ano: linhas, quantidade, linhas
    com preço e quanto custariam (de tabela e corrigido)."""
    if unlinked.empty:
        return pd.DataFrame(columns=["tipo", "ano", "linhas", "qtd", "linhas_com_preco",
                                     "custo_tabela_que_teria", "custo_corrigido_que_teria"])
    u = unlinked.astype({"cod_prod_med": "string", "tipo": "string"}).join(prices, on=PRICE_KEY)
    value = u["preco_tabela"] * u["qtd"]
    u = u.assign(ano=pd.to_datetime(u["mes"]).dt.year, valor=value,
                 corrigido=value * month_factor(u["mes"], inflation),
                 com_preco=u["n_linhas"].where(u["preco_tabela"].notna(), 0))
    return (u.groupby(["tipo", "ano"])
            .agg(linhas=("n_linhas", "sum"), qtd=("qtd", "sum"), linhas_com_preco=("com_preco", "sum"),
                 custo_tabela_que_teria=("valor", "sum"), custo_corrigido_que_teria=("corrigido", "sum"))
            .reset_index())
