"""Consultas do impacto dos prestadores que o app de custo mostra (só leem o que o processamento gravou):
- cut_comparison: a variabilidade entre prestadores no geral e separada (internação x fora), lado a lado;
- procedure_providers: os prestadores de um procedimento, com preço (custo médio por item) e quantidade
  (itens por paciente);
- hospitalization_summary: internações e custo na janela a partir da 1ª internação, por câncer;
- ProviderSankey: o Sankey dos prestadores em volta da 1ª internação (o Sankey do clínico, com o prestador
  de maior custo de cada período no lugar do evento mais frequente)."""
import pandas as pd

from trajectories.config.storage import IMPACT_PERIOD_COLUMN
from trajectories.core.formatting import br_number, thousands
from trajectories.domains.clinical.query.sankey import SankeyAnalysis
from trajectories.domains.cost.build.series import ALL_CANCERS

VIEW_LABEL = {"requisitante": "Profissional (requisitante)", "recebedor": "Instituição (recebedor)"}
# Recortes: dois filtros em cascata. 1º o paciente (todos, não internado, internado); 2º, só do internado, o
# item (feito numa internação dele ou fora). Na janela da internação todos são internados: só o item.
CUT_LABEL = {"geral": "todos os pacientes", "paciente_nao_internado": "paciente não internado",
             "paciente_internado": "paciente internado", "internado_na_internacao": "internado: itens na internação",
             "internado_fora_internacao": "internado: itens fora da internação"}
PATIENT_FILTER = {"geral": "todos", "paciente_nao_internado": "não internado", "paciente_internado": "internado"}
ITEM_FILTER = {"paciente_internado": "todos os itens", "internado_na_internacao": "feitos na internação",
               "internado_fora_internacao": "feitos fora da internação"}
# sufixo das colunas de cada recorte na comparação (custo_medio_paciente_internado...)
SIDES = {"paciente_nao_internado": "nao_internado", "paciente_internado": "internado",
         "internado_na_internacao": "na_internacao", "internado_fora_internacao": "fora_internacao"}
RATIOS = {"razao_internado_nao_internado": ("internado", "nao_internado"),
          "razao_na_fora_internacao": ("na_internacao", "fora_internacao")}
COMPARED = ["n_pacientes", "custo_medio_paciente", "cv_entre_prestadores"]
CANCERS = ("pulmao", "prostata", "colorretal")


def _names(repo):
    names = repo.procedures().set_index("cod_prod_med")
    return names[[c for c in ("procedimento", "rotulo", "categoria") if c in names]]   # antigo: sem categoria


def cut_comparison(repo, period, view, cancer=ALL_CANCERS, year=None, min_providers=2):
    """Uma linha por procedimento (e mês, no mensal): o geral (sem sufixo) e cada recorte lado a lado
    (sufixos de SIDES: não internado, internado e, do internado, na internação e fora). Só os procedimentos
    com pelo menos `min_providers` prestadores no geral. As razões dividem o custo médio por paciente:
    razao_internado_nao_internado = internado ÷ não internado; razao_na_fora_internacao = do internado, na
    internação ÷ fora (2 = custa o dobro). Na janela da internação (todos internados), só na e fora."""
    col = IMPACT_PERIOD_COLUMN[period]
    keys = ["cod_prod_med", col]
    general = repo.variability(period, view, cancer, "geral", min_providers, year)
    if general.empty:
        return pd.DataFrame()
    out = general.set_index(keys)[["n_prestadores", "n_pacientes", "custo_total", "custo_medio_paciente",
                                   "cv_entre_prestadores", "razao_p90_p10"]]
    sides = {c: s for c, s in SIDES.items() if period != "window" or c.startswith("internado_")}
    for cut, suffix in sides.items():
        side = repo.variability(period, view, cancer, cut, 1, year).set_index(keys)[["n_prestadores", *COMPARED]]
        side = side.rename(columns={"cv_entre_prestadores": "cv"})
        out = out.join(side.add_suffix(f"_{suffix}"))
    for name, (a, b) in RATIOS.items():
        if f"custo_medio_paciente_{a}" in out and f"custo_medio_paciente_{b}" in out:
            out[name] = out[f"custo_medio_paciente_{a}"] / out[f"custo_medio_paciente_{b}"]
    out = out.reset_index().join(_names(repo), on="cod_prod_med")
    first = [c for c in ("cod_prod_med", "procedimento", "rotulo", "categoria") if c in out]
    first += [] if period == "year" or period == "window" else [col]
    out = out[first + [c for c in out.columns if c not in first and c != col]]
    return out.sort_values("custo_total", ascending=False, kind="stable").reset_index(drop=True)


def procedure_options(repo, period, view, cancer=ALL_CANCERS, year=None, min_providers=2, month=None):
    """{código: "código · descrição"} dos procedimentos com pelo menos `min_providers` prestadores, do maior
    custo total para o menor. `month` ("AAAA-MM", só no mensal): só os procedimentos daquele mês."""
    v = repo.variability(period, view, cancer, "geral", min_providers, year)
    if month is not None and not v.empty:
        v = v[pd.to_datetime(v[IMPACT_PERIOD_COLUMN["month"]]).dt.strftime("%Y-%m") == month]
    if v.empty:
        return {}
    v = v.groupby("cod_prod_med")["custo_total"].sum().sort_values(ascending=False)
    names = _names(repo)["procedimento"]
    return {c: f"{c} · {names.get(c, '') or ''}" for c in v.index}


def procedure_providers(repo, period, view, cod, cancer=ALL_CANCERS, cut="geral", year=None):
    """Os prestadores de um procedimento: custo médio por paciente = custo médio por item (preço) x itens
    por paciente (quantidade), com o tipo e a especialidade do prestador."""
    years = [int(year)] if year is not None else None
    pp = repo.provider_procedure(period, view, cancer, cut, cod, years)
    if pp.empty:
        return pp
    if period == "year" and year is not None:
        pp = pp[pp["ano"] == int(year)]
    prov = repo.providers(view).set_index("id_prestador")[["tipo_prestador", "especialidade"]]
    pp = pp.join(prov, on="id_prestador")
    cols = ["id_prestador", "tipo_prestador", "especialidade", IMPACT_PERIOD_COLUMN[period], "n_pacientes",
            "n_itens", "custo_total", "custo_medio_paciente", "desvio_padrao_paciente", "custo_medio_item",
            "itens_por_paciente"]
    return pp[cols].sort_values(["n_pacientes", "custo_total"], ascending=False, kind="stable").reset_index(drop=True)


DEFAULT_RANK = 50          # gráfico preço x quantidade: por padrão, os 50 prestadores mais caros


def eligible_providers(providers, min_patients=5):
    """Os prestadores que podem entrar no gráfico preço x quantidade: com pelo menos `min_patients`
    pacientes e com preço e quantidade, do MAIS CARO (custo médio por paciente) para o mais barato."""
    x, y = "itens_por_paciente", "custo_medio_item"
    p = providers.copy()
    for c in (x, y, "n_pacientes", "custo_medio_paciente"):
        p[c] = pd.to_numeric(p[c], errors="coerce").astype(float)
    p = p[(p["n_pacientes"] >= min_patients) & p[x].notna() & p[y].notna()]
    # o preço vem de custo ÷ itens: 113,04 pode sair 113,04000000000001 e o eixo dava zoom nessa diferença
    p[y] = p[y].round(2)
    return p.sort_values(["custo_medio_paciente", "id_prestador"], ascending=[False, True], kind="stable")


def price_quantity_figure(providers, title, min_patients=5, rank=(1, DEFAULT_RANK)):
    """Preço (custo médio por item) x quantidade (itens por paciente), 1 ponto por prestador com pelo menos
    `min_patients` pacientes. Só a faixa `rank` (1 = o mais caro em custo médio por paciente; (1, 50) = os
    50 mais caros): com milhares de prestadores o gráfico vira uma nuvem. As medianas (tracejado) são de
    todos os prestadores com o mínimo de pacientes, para comparar a faixa com o resto. Os eixos vão até o
    percentil 99: os poucos extremos não espremem os outros. Devolve (figura ou None, nº de pontos, nº fora
    da área)."""
    import plotly.express as px

    from trajectories.core.formatting import PLOTLY_SEPARATORS
    x, y = "itens_por_paciente", "custo_medio_item"
    every = eligible_providers(providers, min_patients)
    first, last = max(int(rank[0]), 1), max(int(rank[1]), int(rank[0]))
    p = every.iloc[first - 1:last].copy()
    if p.empty:
        return None, 0, 0
    medians = {x: every[x].median(), y: every[y].median()}
    p["prestador"] = p["id_prestador"].astype(str) + " · " + p["tipo_prestador"].fillna("tipo não informado").astype(str)
    p["tipo"] = p["tipo_prestador"].fillna("tipo não informado").astype(str)
    p["especialidade"] = p["especialidade"].fillna("").astype(str)
    p["posicao"] = range(first, first + len(p))
    lim = {}
    for c in (x, y):       # do percentil 1 ao 99 (e a mediana de todos), com 10% de folga de cada lado
        lo = min(float(p[c].quantile(0.01)), medians[c])
        hi = max(float(p[c].quantile(0.99)), medians[c])
        # folga mínima de 5% do valor: com todos (quase) iguais, o eixo não dá zoom em diferenças de centavos
        pad = max(0.1 * (hi - lo), 0.05 * max(abs(lo), abs(hi))) or 1.0
        lim[c] = (lo - pad, hi + pad)
    outside = int(((p[x] > lim[x][1]) | (p[y] > lim[y][1]) | (p[x] < lim[x][0]) | (p[y] < lim[y][0])).sum())
    fig = px.scatter(p, x=x, y=y, size="n_pacientes", size_max=28, color="tipo", hover_name="prestador",
                     hover_data={"posicao": True, "custo_medio_paciente": ":.2f", "n_pacientes": True,
                                 "especialidade": True, "tipo": False},
                     labels={x: "itens por paciente (quantidade)", y: "custo médio por item, R$ (preço)",
                             "custo_medio_paciente": "custo médio por paciente", "n_pacientes": "pacientes",
                             "posicao": "posição (1 = o mais caro)"},
                     range_x=list(lim[x]), range_y=list(lim[y]), title=title)
    # sem o mínimo, o prestador com poucos pacientes fica menor que 1 pixel perto dos com milhares
    fig.update_traces(marker=dict(sizemin=5, opacity=0.65, line=dict(width=0.5, color="rgba(0,0,0,0.4)")))
    # as linhas tracejadas são as medianas (não um ponto): o valor escrito em cada uma
    fig.add_vline(x=medians[x], line_dash="dash", line_color="gray", annotation_position="top right",
                  annotation_text=f"mediana: {br_number(medians[x], 1)} itens por paciente")
    fig.add_hline(y=medians[y], line_dash="dash", line_color="gray", annotation_position="bottom left",
                  annotation_text=f"mediana: {br_number(medians[y], 2, 'R$ ')} por item")
    fig.update_layout(separators=PLOTLY_SEPARATORS, height=550, legend_title_text="tipo",
                      yaxis=dict(showticklabels=True, tickformat=",.2f", automargin=True),
                      xaxis=dict(showticklabels=True, automargin=True))
    return fig, len(p), outside


def quantity_bars(providers, title, min_patients=5, rank=(1, DEFAULT_RANK)):
    """Preço de tabela (o mesmo para todos): o eixo do preço não diz nada, então mostra só a quantidade, sem
    perder quem é quem. Uma barra por prestador da faixa `rank` do ranking do custo médio por paciente (1 = o
    mais caro, no topo), com o comprimento = itens por paciente, e a mediana de todos os prestadores com
    `min_patients` pacientes ou mais. Devolve (figura ou None, nº de barras, preço por item)."""
    import plotly.express as px

    from trajectories.core.formatting import PLOTLY_SEPARATORS
    x = "itens_por_paciente"
    every = eligible_providers(providers, min_patients)
    first, last = max(int(rank[0]), 1), max(int(rank[1]), int(rank[0]))
    p = every.iloc[first - 1:last].copy()
    if p.empty:
        return None, 0, None
    price = float(every["custo_medio_item"].median())
    p["posicao"] = range(first, first + len(p))
    p["tipo"] = p["tipo_prestador"].fillna("tipo não informado").astype(str)
    p["especialidade"] = p["especialidade"].fillna("").astype(str)
    p["prestador"] = p["posicao"].astype(str) + "º · " + p["id_prestador"].astype(str) + " · " + p["tipo"]
    fig = px.bar(p, x=x, y="prestador", color="tipo", orientation="h", title=title,
                 hover_data={"posicao": True, "n_pacientes": True, "custo_medio_paciente": ":.2f",
                             "especialidade": True, "tipo": False, "prestador": False},
                 labels={x: "itens por paciente (quantidade)", "prestador": "", "n_pacientes": "pacientes",
                         "custo_medio_paciente": "custo médio por paciente",
                         "posicao": "posição (1 = o mais caro)"})
    median = every[x].median()
    fig.add_vline(x=median, line_dash="dash", line_color="gray", annotation_position="top right",
                  annotation_text=f"mediana de todos: {br_number(median, 1)} itens por paciente")
    fig.update_layout(separators=PLOTLY_SEPARATORS, height=max(400, 120 + 18 * len(p)), legend_title_text="tipo",
                      yaxis=dict(categoryorder="array", categoryarray=p["prestador"].tolist()[::-1],
                                 showticklabels=True),
                      xaxis=dict(showticklabels=True))
    return fig, len(p), price


def fixed_price(providers, min_patients=5, tolerance=0.05):
    """True se o preço por item quase não muda entre os prestadores (percentil 90 ÷ 10 abaixo de 1 +
    `tolerance`), como a consulta, de valor de tabela: aí a diferença de custo é de quantidade. Com o custo
    corrigido pela inflação, o preço de tabela é igual no mês; no ano e na janela muda com o mês dos itens."""
    price = eligible_providers(providers, min_patients)["custo_medio_item"]
    lo, hi = price.quantile(0.1), price.quantile(0.9)
    return bool(len(price) > 1 and lo > 0 and hi / lo < 1 + tolerance)


def cancer_masks(patients):
    """{câncer: máscara dos pacientes}: cada câncer e "3 cânceres" (qualquer um dos 3)."""
    flags = {c: patients[f"cancer_{c}"].fillna(False).astype(bool) for c in CANCERS}
    return {**flags, ALL_CANCERS: flags["pulmao"] | flags["prostata"] | flags["colorretal"]}


def hospitalization_summary(repo):
    """Por câncer (e todos os pacientes): quantos foram internados, quantas internações, os dias e o custo
    na janela a partir da 1ª internação (só quem tem a janela inteira nos dados)."""
    p = repo.patients()
    rows = []
    for name, m in {**cancer_masks(p), "todos os pacientes": pd.Series(True, index=p.index)}.items():
        g = p[m.to_numpy()]
        hosp = g[g["paciente_internado"]]
        window = g[g["janela_internacao_completa"]]["custo_janela_internacao"]
        rows.append({"cancer": name, "pacientes": len(g), "internados": len(hosp),
                     "pct_internados": 100 * len(hosp) / len(g) if len(g) else None,
                     "internacoes": int(hosp["n_internacoes"].sum()),
                     "mediana_dias_internado": hosp["dias_internado"].median() if len(hosp) else None,
                     "pacientes_janela_completa": len(window),
                     "custo_medio_janela": window.mean() if len(window) else None,
                     "mediana_custo_janela": window.median() if len(window) else None})
    return pd.DataFrame(rows)


# ---- Sankey dos prestadores
NODES = {"prestador": "Prestador", "tipo_prestador": "Tipo de prestador", "especialidade": "Especialidade"}


def provider_presence(base, providers, node="prestador"):
    """Base do Sankey (paciente, período, prestador, custo) -> (id_pessoa, janela, rotulo, n): o rótulo é o
    prestador ("id · tipo"), o tipo ou a especialidade; n = o custo (o maior custo é o que aparece)."""
    if base.empty:
        return pd.DataFrame(columns=["id_pessoa", "janela", "rotulo", "n"])
    prov = providers.set_index("id_prestador")
    if node == "prestador":
        label = prov.index.astype(str) + " · " + prov["tipo_prestador"].fillna("tipo não informado").astype(str)
        label = pd.Series(label, index=prov.index)
    else:
        label = prov[node].fillna(f"{NODES[node].lower()} não informado").astype(str)
    p = base.assign(rotulo=base["id_prestador"].map(label).fillna("prestador sem cadastro"))
    return p.groupby(["id_pessoa", "janela", "rotulo"])["custo"].sum().rename("n").reset_index()


class ProviderSankey(SankeyAnalysis):
    """Os pacientes passam pelos períodos em volta da 1ª internação; em cada um aparecem pelo prestador
    (ou tipo, ou especialidade) de MAIOR CUSTO para eles. Um filtro (período, prestador) mantém quem teve
    aquele prestador no período, mesmo que não seja o de maior custo."""
    NO_EVENT = "sem item com valor"
    OTHERS = "demais prestadores"

    def __init__(self, presence, patient_ids, windows):
        self.windows = [(w, None, None) for w in windows]
        self.order = list(windows)
        self.base = set(int(i) for i in patient_ids)
        self.sentinel = pd.Series(dtype="string")
        self.presence = presence[presence["id_pessoa"].isin(self.base)].reset_index(drop=True)
        self._per_event = None
        self._dom = None
        self._cache = {}

    @property
    def nearest_windows(self):
        return list(self.order)

    def _base_dominants(self):
        if self._dom is None:
            ids = sorted(self.base)
            dom = (self.presence.sort_values(["id_pessoa", "janela", "n", "rotulo"],
                                             ascending=[True, True, False, True], kind="stable")
                   .drop_duplicates(["id_pessoa", "janela"])
                   .pivot(index="id_pessoa", columns="janela", values="rotulo"))
            self._dom = dom.reindex(index=ids, columns=self.order).fillna(self.NO_EVENT)
        return self._dom

    def figure(self, filters=(), top_k=8, title=None, height=650):
        n = len(self.patients(filters))
        sub = " → ".join(f"{w}: {r}" for w, r in filters) or "base completa"
        return super().figure(filters, top_k, title or f"Em volta da 1ª internação — {thousands(n)} pacientes | {sub}",
                              height)
