"""Números no padrão brasileiro (milhar com ponto, decimal com vírgula) em tudo o que o usuário vê:
textos, cards, tabelas e gráficos."""
import pandas as pd

PLOTLY_SEPARATORS = ",."        # layout.separators do Plotly: decimal "," e milhar "."


def br_number(v, decimals=0, prefix="", suffix=""):
    """1234.5 -> '1.235'; com decimals=2 e prefix='R$ ' -> 'R$ 1.234,50'. Vazio fica vazio."""
    if v is None or pd.isna(v):
        return ""
    s = f"{v:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{prefix}{s}{suffix}"


def thousands(n):
    """15111 -> '15.111'."""
    return br_number(n)
