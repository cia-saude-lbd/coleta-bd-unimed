"""Imputação de medicamentos: quanto o requisitante liga com a executante. O requisitante não tem quantidade; a
executante tem (qtd_producao_item). A ligação é pela solicitação + código do item (id_solic, cod_prod_med):
não existe id da linha, e o nº de linhas do mesmo item pode ser diferente nas duas views.

Lê um bucket de solicitações (id_solic % N_BUCKETS), mês a mês, das duas views, e imprime só números agregados
(nenhum id). O bucket é por solicitação (não por paciente) para todas as linhas de uma solicitação caírem
juntas nas duas views, mesmo quando o paciente vem -1 numa delas.

Na sumatra, com o ambiente do projeto ativo:

    cd src/processing
    nohup python ../../scripts/medir_ligacao_req_exe.py /data/predicao-custo/views 0 16 > medir_ligacao.log 2>&1 &
    tail -f medir_ligacao.log        # Ctrl+C só para de acompanhar; o script continua

Argumentos (opcionais): a pasta das views (padrão /data/predicao-custo/views), o bucket (padrão 0) e o nº de
buckets (padrão 16; use 32 ou 64 se faltar memória). Só lê; não grava nada.

O que sai:
1. linhas sem solicitação (id_solic <= 0), que não têm como ligar;
2. as solicitações do bucket: quantas aparecem nas duas views;
3. por tipo de item: quanto das linhas do requisitante acha o mesmo item na executante (e o contrário), quanto
   da quantidade da executante liga, se o nº de linhas bate e se o paciente é o mesmo;
4. por ano, só medicamento e material: as mesmas porcentagens ano a ano.
Os códigos <= 0 ("NAO INFORMADO") ficam num tipo à parte: na mesma solicitação eles não dizem qual é o item.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/data/predicao-custo/views")
BUCKET = int(sys.argv[2]) if len(sys.argv) > 2 else 0
N_BUCKETS = int(sys.argv[3]) if len(sys.argv) > 3 else 16
KEY = ["id_solic", "cod_prod_med"]
NO_CODE = "CODIGO NAO INFORMADO (<= 0)"
ITEMS = ("MEDICAMENTO", "MATERIAL")
pct = lambda a, b: f"{100 * a / b:5.1f}%" if b else "   -  "


def read_view(view, qty=None):
    """Uma linha por (id_solic, cod_prod_med) do bucket: tipo, 1º ano, um paciente (> 0), nº de linhas e a
    soma da quantidade (com o sinal: estorno é negativo). Devolve também as linhas sem solicitação."""
    folder = BASE / view
    months = sorted(p.name.split("=", 1)[1] for p in folder.glob("competencia_mes=*"))
    if not months:
        sys.exit(f"sem competências em {folder}")
    parts, no_solic, total = [], 0, 0
    for ym in months:
        cols = KEY + ["dsc_tipo_prod_med", "id_pessoa_cliente"] + ([qty] if qty else [])
        d = pd.read_parquet(folder / f"competencia_mes={ym}", columns=cols)
        total += len(d)
        solic = pd.to_numeric(d["id_solic"], errors="coerce")
        no_solic += int((solic.isna() | (solic <= 0)).sum())
        keep = (solic > 0) & (solic % N_BUCKETS == BUCKET)
        d = d[keep]
        code = pd.to_numeric(d["cod_prod_med"], errors="coerce")
        patient = pd.to_numeric(d["id_pessoa_cliente"], errors="coerce")
        t = pd.DataFrame({
            "id_solic": solic[keep].astype("int64"),
            "cod_prod_med": code.fillna(-1).astype("int64"),
            "tipo": d["dsc_tipo_prod_med"].fillna("?").where(code > 0, NO_CODE),
            "ano": int(ym[:4]),
            "paciente": patient.where(patient > 0),
            "qtd": pd.to_numeric(d[qty], errors="coerce").fillna(0) if qty else 1.0,
        })
        parts.append(t.groupby(KEY).agg(tipo=("tipo", "first"), ano=("ano", "min"), paciente=("paciente", "max"),
                                        linhas=("ano", "size"), qtd=("qtd", "sum")))
        print(f"   {view} {ym}: {len(d):,} linhas no bucket", flush=True)
    a = pd.concat(parts).groupby(level=[0, 1]).agg(tipo=("tipo", "first"), ano=("ano", "min"),
                                                   paciente=("paciente", "max"), linhas=("linhas", "sum"),
                                                   qtd=("qtd", "sum"))
    return a, no_solic, total, months


print(f"== bucket {BUCKET} de {N_BUCKETS} (id_solic % {N_BUCKETS}), views em {BASE}", flush=True)
req, req_no_solic, req_total, req_months = read_view("requisitante")
exe, exe_no_solic, exe_total, exe_months = read_view("executante", "qtd_producao_item")

print(f"\n== 1. linhas sem solicitação (id_solic <= 0), na base inteira (não só no bucket)")
print(f"   requisitante: {req_no_solic:,} de {req_total:,} ({pct(req_no_solic, req_total).strip()})"
      f"  | competências {req_months[0]} a {req_months[-1]}")
print(f"   executante:   {exe_no_solic:,} de {exe_total:,} ({pct(exe_no_solic, exe_total).strip()})"
      f"  | competências {exe_months[0]} a {exe_months[-1]}")

s_req = set(req.index.get_level_values(0))
s_exe = set(exe.index.get_level_values(0))
both_s = len(s_req & s_exe)
print(f"\n== 2. solicitações do bucket")
print(f"   requisitante {len(s_req):,} | executante {len(s_exe):,} | nas duas {both_s:,}")
print(f"   do requisitante, achadas na executante: {pct(both_s, len(s_req))}")
print(f"   da executante, achadas no requisitante: {pct(both_s, len(s_exe))}")

j = req.join(exe, how="outer", lsuffix="_req", rsuffix="_exe")
in_req, in_exe = j["linhas_req"].notna(), j["linhas_exe"].notna()
both = in_req & in_exe
j["tipo"] = j["tipo_req"].fillna(j["tipo_exe"])
j["ano"] = j[["ano_req", "ano_exe"]].min(axis=1).astype(int)
j = j.fillna({"linhas_req": 0, "linhas_exe": 0, "qtd_exe": 0})
known = both & j["paciente_req"].notna() & j["paciente_exe"].notna()
same_patient = known & (j["paciente_req"] == j["paciente_exe"])
filled = both & j["paciente_req"].isna() & j["paciente_exe"].notna()


COUNTS = ["itens_req", "itens_exe", "linhas_req", "linhas_exe", "paciente_so_na_exe"]


def as_table(t):
    return t.round(1).astype({c: "int64" for c in COUNTS if c in t}).to_string()


def summary(g):
    b, k = both.loc[g.index], known.loc[g.index]
    return pd.Series({
        "itens_req": int(in_req.loc[g.index].sum()),
        "itens_exe": int(in_exe.loc[g.index].sum()),
        "linhas_req": int(g["linhas_req"].sum()),
        "req_ligadas_%": 100 * g.loc[b, "linhas_req"].sum() / g["linhas_req"].sum() if g["linhas_req"].sum() else np.nan,
        "linhas_exe": int(g["linhas_exe"].sum()),
        "exe_ligadas_%": 100 * g.loc[b, "linhas_exe"].sum() / g["linhas_exe"].sum() if g["linhas_exe"].sum() else np.nan,
        "qtd_exe_ligada_%": 100 * g.loc[b, "qtd_exe"].sum() / g["qtd_exe"].sum() if g["qtd_exe"].sum() else np.nan,
        "mesmo_n_linhas_%": 100 * (g.loc[b, "linhas_req"] == g.loc[b, "linhas_exe"]).mean() if b.any() else np.nan,
        "mesmo_paciente_%": 100 * same_patient.loc[g.index].sum() / k.sum() if k.any() else np.nan,
        "paciente_so_na_exe": int(filled.loc[g.index].sum()),
    })


with pd.option_context("display.width", 250, "display.max_columns", 20):
    by_type = j.groupby("tipo").apply(summary, include_groups=False).sort_values("linhas_req", ascending=False)
    print(f"\n== 3. por tipo de item (item = solicitação + código)")
    print("   req_ligadas_%: linhas do requisitante cujo item aparece na executante (o que ganha quantidade)")
    print("   exe_ligadas_% / qtd_exe_ligada_%: linhas e quantidade da executante cujo item aparece no requisitante")
    print("   paciente_so_na_exe: itens com paciente -1 no requisitante e o paciente na executante")
    print("   " + as_table(by_type).replace("\n", "\n   "))

    items = j[j["tipo"].isin(ITEMS)]
    by_year = items.groupby(["tipo", "ano"]).apply(summary, include_groups=False)
    cols = ["linhas_req", "req_ligadas_%", "linhas_exe", "exe_ligadas_%", "qtd_exe_ligada_%", "mesmo_n_linhas_%",
            "mesmo_paciente_%"]
    print(f"\n== 4. por ano: medicamento e material")
    print("   " + as_table(by_year[cols]).replace("\n", "\n   "))
print("\nfim", flush=True)
