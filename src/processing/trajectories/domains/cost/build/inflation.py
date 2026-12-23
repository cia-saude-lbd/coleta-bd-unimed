"""Inflação do custo. O preço da view é de tabela, o mesmo em todo o período (a consulta 10101012 vale
R$ 113,04 de 2015 a 2025), então não cresce com os anos. O `custo` de cada procedimento é o corrigido:

    custo = (custo_tabela + custo_impu_med_mat) × fator do mês     fator(mês) = índice(mês) ÷ índice(mês-base)

e o preço da view fica em `custo_tabela`. `custo_impu_med_mat` é o custo imputado de medicamento e material
(vazio até `main.py cost impute`; ver drug_prices/imputation.py), na mesma escala do `custo_tabela`.
Pacientes, séries e impacto somam o `custo`: todos corrigidos.
O índice é a variação mensal do IBGE acumulada (config/ipca_mensal.csv). O mês-base
(rules.INFLATION_BASE_MONTH) é o mês a que o preço de tabela se refere: nele o fator é 1. Trocar o
mês-base só multiplica tudo por uma constante: o crescimento de um mês para o outro é sempre o do
índice. A tabela aplicada fica em <processamento>/inflacao.parquet, 1 linha por mês.

Fonte de config/ipca_mensal.csv (variação mensal, em %): IBGE, SIDRA, tabelas 1419 (2015 a 2019) e 7060
(2020 em diante), variável 63. O índice geral é a mesma série 433 do Banco Central (SGS). Para estender:
https://apisidra.ibge.gov.br/values/t/7060/n1/all/v/63/p/202001-202512/c315/7169,7660,7683,7684,7690,7662"""
from pathlib import Path

import pandas as pd

INDEX_FILE = Path(__file__).resolve().parents[3] / "config" / "ipca_mensal.csv"
# as colunas de ipca_mensal.csv (entre parênteses, o código do IBGE na classificação 315)
INDICES = {
    "ipca": "IPCA, índice geral (7169)",
    "ipca_saude": "IPCA, 6. Saúde e cuidados pessoais (7660)",
    "ipca_servicos_saude": "IPCA, 62. Serviços de saúde (7683)",
    "ipca_servicos_medicos": "IPCA, 6201. Serviços médicos e dentários (7684)",
    "ipca_lab_hospitalar": "IPCA, 6202. Serviços laboratoriais e hospitalares (7690)",
    "ipca_farmaceuticos": "IPCA, 6101. Produtos farmacêuticos (7662)",
}
NO_INDEX = "nenhum"                    # index=None: sem correção (fator 1 em todo mês)
TABLE_COLUMNS = ["mes", "indice", "variacao_mensal", "fator"]
TABLE_PRICE = "custo_tabela"           # o preço da view, sem a inflação
IMPUTED = "custo_impu_med_mat"         # o custo imputado de medicamento e material, sem a inflação
FROM_EXECUTANTE = "qtd_executante"     # a quantidade do imputado veio da executante (não: conta 1)


def inflation_table(index, base_month, path=INDEX_FILE):
    """1 linha por mês de ipca_mensal.csv: mes (1º dia), indice (a coluna usada), variacao_mensal (%) e
    fator (1 no mês-base). index=None: sem correção (variação 0, fator 1 em todo mês)."""
    monthly = pd.read_csv(path, dtype={"mes": "string"})
    if index is not None and (index not in INDICES or index not in monthly):
        raise ValueError(f"Unknown inflation index '{index}': use one of {', '.join(INDICES)}.")
    rate = monthly[index] if index is not None else pd.Series(0.0, index=monthly.index)
    level = (1 + rate / 100).cumprod()              # o índice acumulado, do 1º mês em diante
    base = level[monthly["mes"] == base_month]
    if base.empty:
        raise ValueError(f"Base month {base_month} is not in {path.name} "
                         f"({monthly['mes'].iloc[0]} to {monthly['mes'].iloc[-1]}).")
    return pd.DataFrame({"mes": pd.to_datetime(monthly["mes"]), "indice": index or NO_INDEX,
                         "variacao_mensal": rate, "fator": level / base.iloc[0]})[TABLE_COLUMNS]


def month_factor(dates, table):
    """O fator do mês de cada data. Um mês fora da tabela é erro: o custo corrigido não pode ficar vazio."""
    months = pd.to_datetime(pd.Series(dates)).dt.to_period("M").dt.start_time
    factor = months.map(table.set_index("mes")["fator"])
    missing = sorted(months[factor.isna()].dt.strftime("%Y-%m").unique())
    if missing:
        raise ValueError(f"Months without inflation in {INDEX_FILE.name}: {', '.join(missing)}.")
    return factor.to_numpy(dtype="float64")


def add_inflation(items, table):
    """Grava (ou refaz) o custo corrigido: `custo` = (custo_tabela + custo_impu_med_mat) × fator do mês
    (`table`, de inflation_table), com `custo_tabela`, `custo_impu_med_mat` e `qtd_executante` logo depois
    de `custo`. Sem custo_tabela, o `custo` é o da tabela. Sem as colunas da imputação, elas entram vazias.
    O `custo` só fica vazio quando as duas parcelas estão vazias (item sem valor)."""
    price = items[TABLE_PRICE] if TABLE_PRICE in items.columns else items["custo"]
    imputed = (items[IMPUTED] if IMPUTED in items.columns
               else pd.Series(float("nan"), index=items.index, dtype="float64"))
    from_executante = (items[FROM_EXECUTANTE].astype("boolean") if FROM_EXECUTANTE in items.columns
                       else pd.Series(pd.NA, index=items.index, dtype="boolean"))
    items = items.drop(columns=[TABLE_PRICE, IMPUTED, FROM_EXECUTANTE], errors="ignore")
    total = price.astype("float64").add(imputed.astype("float64"), fill_value=0)   # NaN só se as duas forem NaN
    items["custo"] = total.to_numpy() * month_factor(items["data"], table)
    at = items.columns.get_loc("custo") + 1
    items.insert(at, TABLE_PRICE, price.to_numpy())
    items.insert(at + 1, IMPUTED, imputed.to_numpy(dtype="float64"))
    items.insert(at + 2, FROM_EXECUTANTE, from_executante.array)
    return items
