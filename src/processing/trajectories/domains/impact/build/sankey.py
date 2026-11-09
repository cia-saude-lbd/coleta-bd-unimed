"""Base do Sankey dos prestadores (PP2): em cada período em volta da 1ª internação (a sentinela de
internação), quanto cada prestador custou para cada paciente. O app escolhe, em cada período, o prestador
(ou o tipo, ou a especialidade) de maior custo do paciente e desenha os fluxos.

Só os pacientes com câncer com a janela inteira nos dados (os mesmos da janela a partir da 1ª internação).
Períodos: 2 antes, a própria 1ª internação (início ao fim do episódio) e 3 depois do fim dela, até o fim da
janela. Os meses contam a partir do início da 1ª internação."""
import pandas as pd

# (nome, mês inicial, mês final) a partir do início da 1ª internação; None = a própria internação
WINDOWS = (("-6 a -3m", -6, -3), ("-3 a 0m", -3, 0), ("1ª internação", None, None),
           ("até 3m depois", 0, 3), ("3 a 6m depois", 3, 6), ("6 a 12m depois", 6, 12))
SANKEY_COLUMNS = ["id_pessoa", "janela", "id_prestador", "custo", "n_itens"]


def windows_up_to(months):
    """Os períodos que cabem na janela de `months` meses depois da 1ª internação."""
    return tuple(w for w in WINDOWS if w[2] is None or w[2] <= int(months))


def sankey_presence(items, first, months):
    """items: itens com valor e com prestador dos pacientes com câncer; first: id_pessoa -> inicio, fim da
    1ª internação (só os pacientes com a janela inteira) -> SANKEY_COLUMNS."""
    if items.empty or first.empty:
        return pd.DataFrame(columns=SANKEY_COLUMNS)
    v = items[["id_pessoa", "data", "id_prestador", "custo"]].merge(
        first.rename_axis("id_pessoa").reset_index()[["id_pessoa", "inicio", "fim"]], on="id_pessoa")
    if v.empty:
        return pd.DataFrame(columns=SANKEY_COLUMNS)
    data, start, end = v["data"], v["inicio"], v["fim"]
    janela = pd.Series(pd.NA, index=v.index, dtype="string")
    for name, a, b in windows_up_to(months):
        if a is None:
            hit = (data >= start) & (data <= end)
        else:
            hit = (data >= start + pd.DateOffset(months=a)) & (data < start + pd.DateOffset(months=b))
            if a >= 0:                                # depois: só o que vem após o fim da 1ª internação
                hit &= data > end
        janela = janela.mask(hit.to_numpy() & janela.isna().to_numpy(), name)
    v = v.assign(janela=janela).dropna(subset=["janela"])
    g = v.groupby(["id_pessoa", "janela", "id_prestador"])
    return pd.DataFrame({"custo": g["custo"].sum(), "n_itens": g.size()}).reset_index()[SANKEY_COLUMNS]
