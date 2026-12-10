"""Inflação do custo. O preço da view é de tabela, o mesmo em todo o período (a consulta 10101012 vale
R$ 113,04 de 2015 a 2025), então o custo não cresce com os anos. As séries ganham `custo_corrigido` =
custo × fator do mês:

    fator(mês) = índice(mês) ÷ índice(mês-base)

O índice é a variação mensal do IBGE acumulada (config/ipca_mensal.csv). O mês-base
(rules.INFLATION_BASE_MONTH) é o mês a que o preço de tabela se refere: nele o fator é 1, antes dele é
menor que 1. Trocar o mês-base só multiplica tudo por uma constante: o crescimento de um mês para o
outro é sempre o do índice. A tabela aplicada fica em series/inflacao.parquet, 1 linha por mês.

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
TABLE_COLUMNS = ["mes", "indice", "variacao_mensal", "fator"]


def inflation_table(index, base_month, path=INDEX_FILE):
    """1 linha por mês de ipca_mensal.csv: mes (1º dia), indice (a coluna usada), variacao_mensal (%) e
    fator (1 no mês-base)."""
    monthly = pd.read_csv(path, dtype={"mes": "string"})
    if index not in INDICES or index not in monthly:
        raise ValueError(f"Unknown inflation index '{index}': use one of {', '.join(INDICES)}.")
    level = (1 + monthly[index] / 100).cumprod()              # o índice acumulado, do 1º mês em diante
    base = level[monthly["mes"] == base_month]
    if base.empty:
        raise ValueError(f"Base month {base_month} is not in {path.name} "
                         f"({monthly['mes'].iloc[0]} to {monthly['mes'].iloc[-1]}).")
    return pd.DataFrame({"mes": pd.to_datetime(monthly["mes"]), "indice": index,
                         "variacao_mensal": monthly[index], "fator": level / base.iloc[0]})[TABLE_COLUMNS]


def month_factor(dates, table):
    """O fator do mês de cada data. Um mês fora da tabela é erro: o custo corrigido não pode ficar vazio."""
    months = pd.to_datetime(dates).dt.to_period("M").dt.start_time
    factor = months.map(table.set_index("mes")["fator"])
    missing = sorted(months[factor.isna()].dt.strftime("%Y-%m").unique())
    if missing:
        raise ValueError(f"Months without inflation in {INDEX_FILE.name}: {', '.join(missing)}.")
    return factor
