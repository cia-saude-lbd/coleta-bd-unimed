"""PP2: quanto do custo de cada view tem prestador identificado. Lê um bucket de pacientes
(id_pessoa_cliente % 16), mês a mês, e imprime só números agregados (nenhum id).

Na sumatra, da raiz do repositório e com o ambiente do projeto ativo:

    nohup python scripts/medir_prestadores.py /data/predicao-custo/views 0 > ~/medir_prestadores.log 2>&1 &
    tail -f ~/medir_prestadores.log        # Ctrl+C só para de acompanhar; o script continua

Argumentos (opcionais): a pasta das views (padrão /data/predicao-custo/views) e o bucket (padrão 0).
Só lê; não grava nada.
"""
import sys
from pathlib import Path

import pandas as pd

BASE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/data/predicao-custo/views")
BUCKET = int(sys.argv[2]) if len(sys.argv) > 2 else 0
VIEWS = {   # view: (id do prestador, tipo do prestador, quantidade)
    "requisitante": ("id_pessoa_prestador_req", "dsc_tipo_prestador_req", None),
    "executante": ("id_pessoa_prestador", "dsc_tipo_prestador", "qtd_producao_item"),
    "recebedor": ("id_pessoa_prestador_receb", "dsc_tipo_prestador_receb", "qtd_producao_item"),
}
pct = lambda a, b: f"{100 * a / b:5.1f}%" if b else "  -  "

for view, (pid, ptype, qty) in VIEWS.items():
    folder = BASE / view
    months = sorted(p.name.split("=", 1)[1] for p in folder.glob("competencia_mes=*"))
    if not months:
        print(f"\n== {view}: sem competências em {folder}")
        continue
    parts, ptypes = [], []
    for ym in months:
        cols = ["id_pessoa_cliente", "vlr_unid_proced", "dsc_tipo_prod_med", "dsc_tipo_local_atend", pid, ptype]
        d = pd.read_parquet(folder / f"competencia_mes={ym}", columns=cols + ([qty] if qty else []))
        d = d[pd.to_numeric(d["id_pessoa_cliente"], errors="coerce") % 16 == BUCKET]
        value = pd.to_numeric(d["vlr_unid_proced"], errors="coerce")
        q = pd.to_numeric(d[qty], errors="coerce") if qty else pd.Series(1.0, index=d.index)
        cost = (value.where(value > 0) * q).fillna(0)                 # com o sinal: estorno é negativo
        no_provider = pd.to_numeric(d[pid], errors="coerce").fillna(-1) <= 0
        t = pd.DataFrame({"ano": ym[:4], "custo": cost, "sem_prestador": no_provider,
                          "tipo_item": d["dsc_tipo_prod_med"].fillna("?"),
                          "internacao": d["dsc_tipo_local_atend"].eq("INTERNACAO EM HOSPITAL"),
                          "negativa": q < 0})
        parts.append(t.groupby(["ano", "sem_prestador", "tipo_item", "internacao", "negativa"])
                     .agg(custo=("custo", "sum"), linhas=("custo", "size")).reset_index())
        ptypes.append(cost[~no_provider].groupby(d.loc[~no_provider, ptype].fillna("?")).sum())
    a = pd.concat(parts).groupby(["ano", "sem_prestador", "tipo_item", "internacao", "negativa"]).sum().reset_index()
    total, lines = a["custo"].sum(), a["linhas"].sum()
    miss = a[a["sem_prestador"]]
    print(f"\n== {view}: {len(months)} competências ({months[0]} a {months[-1]}), bucket {BUCKET}")
    print(f"   linhas {lines:,} | custo R$ {total:,.0f} | custo SEM prestador {pct(miss['custo'].sum(), total)}")
    for label, mask in (("na internação", a["internacao"]), ("fora da internação", ~a["internacao"])):
        print(f"   {label:19s} custo R$ {a.loc[mask, 'custo'].sum():>15,.0f} | sem prestador "
              f"{pct(a.loc[mask & a['sem_prestador'], 'custo'].sum(), a.loc[mask, 'custo'].sum())}")
    if qty:
        neg = a[a["negativa"]]
        print(f"   quantidade negativa (estorno): {pct(neg['linhas'].sum(), lines)} das linhas, "
              f"R$ {neg['custo'].sum():,.0f}")
    by_year = a.groupby("ano").apply(lambda g: pct(g.loc[g["sem_prestador"], "custo"].sum(), g["custo"].sum()),
                                     include_groups=False)
    print("   sem prestador por ano: " + "  ".join(f"{y} {v.strip()}" for y, v in by_year.items()))
    by_item = a.groupby("tipo_item").apply(lambda g: pd.Series({
        "custo_%": 100 * g["custo"].sum() / total,
        "sem_prestador_%": 100 * g.loc[g["sem_prestador"], "custo"].sum() / g["custo"].sum() if g["custo"].sum() else 0}),
        include_groups=False)
    print("   por tipo de item (só com custo):")
    print(by_item[by_item["custo_%"].abs() > 0].round(1).sort_values("custo_%", ascending=False).to_string()
          .replace("\n", "\n     "))
    pt = pd.concat(ptypes).groupby(level=0).sum().sort_values(ascending=False)
    print("   custo COM prestador, por tipo de prestador:")
    print((100 * pt / pt.sum()).round(1).head(10).to_string().replace("\n", "\n     "))
