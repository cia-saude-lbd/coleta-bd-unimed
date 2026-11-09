"""Consultas do impacto dos prestadores que o app de custo mostra (só leem o que o processamento gravou):
- cut_comparison: a variabilidade entre prestadores no geral e separada (internação x fora), lado a lado;
- procedure_providers: os prestadores de um procedimento, com preço (custo médio por item) e quantidade
  (itens por paciente);
- hospitalization_summary: internações e custo na janela a partir da 1ª internação, por câncer;
- ProviderSankey: o Sankey dos prestadores em volta da 1ª internação (o Sankey do clínico, com o prestador
  de maior custo de cada período no lugar do evento mais frequente)."""
import pandas as pd

from trajectories.config.storage import IMPACT_PERIOD_COLUMN
from trajectories.core.formatting import thousands
from trajectories.domains.clinical.query.sankey import SankeyAnalysis
from trajectories.domains.cost.build.series import ALL_CANCERS

VIEW_LABEL = {"requisitante": "Profissional (requisitante)", "recebedor": "Instituição (recebedor)"}
# como separar internado e não internado: pelo item (feito numa internação?) ou pelo paciente (já foi
# internado?). Na janela da internação, todos foram internados: só pelo item.
SPLITS = {"item": ("em_internacao", "fora_internacao"), "paciente": ("paciente_internado", "paciente_nao_internado")}
CUT_LABEL = {"geral": "geral", "em_internacao": "na internação", "fora_internacao": "fora da internação",
             "paciente_internado": "paciente internado", "paciente_nao_internado": "paciente não internado"}
COMPARED = ["n_pacientes", "custo_medio_paciente", "cv_entre_prestadores"]
CANCERS = ("pulmao", "prostata", "colorretal")


def _names(repo):
    return repo.procedures().set_index("cod_prod_med")[["procedimento", "rotulo"]]


def cut_comparison(repo, period, view, cancer=ALL_CANCERS, year=None, split="item", min_providers=2):
    """Uma linha por procedimento (e mês, no mensal): o geral e os dois lados da separação lado a lado.
    Só os procedimentos com pelo menos `min_providers` prestadores no geral. razao_custo_<a>_<b> = o custo
    médio por paciente de um lado dividido pelo do outro (ex.: 2,3 = na internação custa 2,3x)."""
    col = IMPACT_PERIOD_COLUMN[period]
    a, b = SPLITS[split]
    keys = ["cod_prod_med", col]
    general = repo.variability(period, view, cancer, "geral", min_providers, year)
    if general.empty:
        return pd.DataFrame()
    out = general.set_index(keys)[["n_prestadores", "n_pacientes", "custo_total", "custo_medio_paciente",
                                   "cv_entre_prestadores", "razao_p90_p10"]]
    for cut in (a, b):
        side = repo.variability(period, view, cancer, cut, 1, year).set_index(keys)[["n_prestadores", *COMPARED]]
        side = side.rename(columns={"cv_entre_prestadores": "cv"})
        out = out.join(side.add_suffix(f"_{cut}"))
    out[f"razao_custo_{a}_{b}"] = out[f"custo_medio_paciente_{a}"] / out[f"custo_medio_paciente_{b}"]
    out = out.reset_index().join(_names(repo), on="cod_prod_med")
    first = ["cod_prod_med", "procedimento", "rotulo"] + ([] if period == "year" or period == "window" else [col])
    out = out[first + [c for c in out.columns if c not in first and c != col]]
    return out.sort_values("custo_total", ascending=False, kind="stable").reset_index(drop=True)


def procedure_options(repo, period, view, cancer=ALL_CANCERS, year=None, min_providers=2):
    """{código: "código · descrição"} dos procedimentos com pelo menos `min_providers` prestadores, do maior
    custo total para o menor."""
    v = repo.variability(period, view, cancer, "geral", min_providers, year)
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
