"""Impacto dos prestadores (PP2): procedimentos -> prestador x procedimento (cod_prod_med) x período (mês, ano
e a janela de N meses a partir da 1ª internação), com o custo total, os pacientes, o custo médio por paciente
(total / pacientes) e o desvio do custo entre os pacientes; e a variabilidade desse custo médio entre os
prestadores do mesmo procedimento.

Só os pacientes com um dos 3 cânceres (coluna cancer: cada câncer e "3 cânceres") e só os itens com valor
e com prestador. Estorno (custo negativo, só nas views com quantidade) entra somado com o sinal. Cada linha
sai em vários recortes (coluna recorte), dois filtros em cascata: o paciente (todos, não internado,
internado) e, só do internado, o item (feito numa internação dele ou fora). Na janela, todos são internados.

Roda por bucket (cada paciente está em um bucket só): cada bucket grava parciais com n, soma e soma dos
quadrados do custo por paciente, e a soma dos buckets dá a média e o desvio exatos (ProviderReducer)."""
import numpy as np
import pandas as pd

from trajectories.config.storage import (IMPACT_PERIOD_COLUMN, PROCEDURE_COLUMNS_DIM, PROVIDER_COLUMNS,
                                         PROVIDER_PROCEDURE_COLUMNS, VARIABILITY_COLUMNS)
from trajectories.core.build.categories import add_category
from trajectories.domains.cost.build.series import ALL_CANCERS
from trajectories.domains.impact.build.hospitalizations import HospitalizationBuilder

PARTIAL_MEASURES = ["n_pacientes", "soma", "soma2", "n_itens"]
READ_COLUMNS = ["id_pessoa", "data", "cod_prod_med", "procedimento", "tipo", "rotulo", "custo",
                "local_atendimento", "id_prestador", "especialidade", "tipo_prestador"]


def consultation_as_one(rotulo):
    """consulta: <especialidade> -> consulta (a especialidade fica na coluna do prestador)."""
    return rotulo.astype("string").str.replace(r"^consulta:.*$", "consulta", regex=True)


def has_value(cost):
    """Máscara (numpy) do custo conhecido e diferente de zero (o vazio não é custo: NaN != 0 daria True)."""
    cost = pd.to_numeric(cost, errors="coerce")
    return (cost.notna() & cost.ne(0)).to_numpy(dtype=bool)


def usable(items, view=None, report=None):
    """Itens com valor (custo diferente de zero, com o sinal) e com prestador. Com report, conta o que
    fica de fora e os estornos."""
    valued = items[has_value(items["custo"])]
    has_provider = valued["id_prestador"].gt(0).fillna(False).to_numpy()
    if report is not None:
        report.add(f"{view}_itens_com_valor", len(valued))
        report.add(f"{view}_itens_sem_prestador", (~has_provider).sum())
        report.add(f"{view}_custo_sem_prestador_reais", round(float(valued.loc[~has_provider, "custo"].sum())))
        negative = valued["custo"].lt(0).to_numpy()
        report.add(f"{view}_itens_estorno", negative.sum())
        report.add(f"{view}_custo_estorno_reais", round(float(valued.loc[negative, "custo"].sum())))
    return valued[has_provider]


def general_dimensions(items):
    """Contagens das dimensões que usam todos os pacientes: tipo e especialidade de cada prestador e
    descrição/rótulo de cada código (todos os itens, com ou sem valor)."""
    valid = usable(items)
    out = {f"prov_{col}": valid.groupby(["id_prestador", col]).size().rename("n").reset_index()
           for col in ("tipo_prestador", "especialidade")}
    dim = items.assign(rotulo=consultation_as_one(items["rotulo"]))
    out["procedure_names"] = (dim.groupby(["cod_prod_med", "procedimento", "rotulo", "tipo"], dropna=False)
                              .size().rename("n").reset_index())
    return out


def mode_by(df, key, col):
    """O valor mais frequente de `col` para cada `key`, a partir de contagens (coluna n)."""
    d = df.dropna(subset=[col]).sort_values([key, "n", col], ascending=[True, False, True], kind="stable")
    return d.drop_duplicates(key).set_index(key)[col]


class ProviderProcedureBuilder:
    """Parciais de 1 bucket. `view` é a visão do prestador (requisitante = o profissional que pediu)."""

    def __init__(self, view, cancer_groups, hospitalized, report, count_usable=True):
        self.view = view
        self.count_usable = count_usable              # False: o que fica de fora já foi contado (recebedor)
        self.cancer_groups = cancer_groups            # {câncer: ids}, com "3 cânceres"
        self.all_cancer = cancer_groups[ALL_CANCERS]
        self.hospitalized = set(hospitalized)         # pacientes com alguma internação
        self.report = report

    def usable(self, items):
        return usable(items, self.view, self.report if self.count_usable else None)

    def _patient_month(self, items):
        """prestador x procedimento x mês x paciente, já com câncer e recorte (o nível do paciente)."""
        v = items[items["id_pessoa"].isin(self.all_cancer).to_numpy()]
        self.report.add(f"{self.view}_itens_pacientes_cancer", len(v))
        if v.empty:
            return pd.DataFrame(columns=["cancer", "recorte", "id_prestador", "cod_prod_med", "mes", "id_pessoa",
                                         "custo", "n_itens"])
        v = v.assign(mes=v["data"].dt.to_period("M").dt.start_time)
        keys = ["id_prestador", "cod_prod_med", "mes", "id_pessoa"]
        pm = v.groupby([*keys, "em_internacao"]).agg(custo=("custo", "sum"), n_itens=("custo", "size")).reset_index()
        general = pm.groupby(keys)[["custo", "n_itens"]].sum().reset_index()
        self.report.add(f"{self.view}_paciente_mes_custo_negativo", int(general["custo"].lt(0).sum()))
        inside = pm["em_internacao"].to_numpy(dtype=bool)
        hosp = general["id_pessoa"].isin(self.hospitalized).to_numpy()
        hosp_pm = pm["id_pessoa"].isin(self.hospitalized).to_numpy()
        # 1º o paciente; 2º, só do internado, o item (feito numa internação dele ou fora)
        cuts = {"geral": general, "paciente_nao_internado": general[~hosp], "paciente_internado": general[hosp],
                "internado_na_internacao": pm[inside & hosp_pm].drop(columns="em_internacao"),
                "internado_fora_internacao": pm[~inside & hosp_pm].drop(columns="em_internacao")}
        by_cut = pd.concat([d.assign(recorte=c) for c, d in cuts.items() if len(d)], ignore_index=True)
        parts = [by_cut[by_cut["id_pessoa"].isin(ids).to_numpy()].assign(cancer=cancer)
                 for cancer, ids in self.cancer_groups.items()]
        return pd.concat(parts, ignore_index=True)

    @staticmethod
    def _empty_partials(period):
        col = IMPACT_PERIOD_COLUMN[period]
        return {f"pp_{period}": pd.DataFrame(columns=["cancer", "recorte", "id_prestador", "cod_prod_med", col,
                                                     *PARTIAL_MEASURES]),
                f"proc_{period}": pd.DataFrame(columns=["cancer", "recorte", "cod_prod_med", col, "n_pacientes",
                                                       "custo"])}

    @staticmethod
    def _aggregate(level, period):
        """Nível do paciente (cancer, recorte, prestador, código, período, paciente: custo, n_itens) ->
        parciais pp_ (n, soma, soma dos quadrados) e proc_ (o paciente conta uma vez no procedimento)."""
        col = IMPACT_PERIOD_COLUMN[period]
        keys = ["cancer", "recorte", "id_prestador", "cod_prod_med", col]
        g = level.assign(custo2=level["custo"] ** 2).groupby(keys)
        pp = pd.DataFrame({"n_pacientes": g.size(), "soma": g["custo"].sum(), "soma2": g["custo2"].sum(),
                           "n_itens": g["n_itens"].sum()}).reset_index().sort_values(col, kind="stable")
        # pacientes do procedimento (todos os prestadores juntos): o paciente conta uma vez só
        per_patient = level.groupby(["cancer", "recorte", "cod_prod_med", col, "id_pessoa"])["custo"].sum()
        gp = per_patient.groupby(level=["cancer", "recorte", "cod_prod_med", col])
        proc = pd.DataFrame({"n_pacientes": gp.size(), "custo": gp.sum()}).reset_index()
        return {f"pp_{period}": pp, f"proc_{period}": proc}

    def partials(self, items):
        """{nome: DataFrame} das parciais do bucket: prestador x procedimento (pp_) e procedimento (proc_),
        por mês e ano. Os itens precisam da coluna em_internacao."""
        pm = self._patient_month(self.usable(items))
        if pm.empty:                                   # bucket sem paciente com câncer
            return {**self._empty_partials("month"), **self._empty_partials("year")}
        year = (pm.assign(ano=pm["mes"].dt.year)
                .groupby(["cancer", "recorte", "id_prestador", "cod_prod_med", "ano", "id_pessoa"])
                [["custo", "n_itens"]].sum().reset_index())
        return {**self._aggregate(pm, "month"), **self._aggregate(year, "year")}

    def window_partials(self, items, windows, months):
        """Parciais da janela (pp_window, proc_window): os itens de cada paciente com câncer de
        [1ª internação, + `months` meses), só dos pacientes de `windows` (janela inteira nos dados; ver
        HospitalizationBuilder.window_ends). Todos são internados: geral e o item (na internação ou fora)."""
        v = usable(items)
        v = v[v["id_pessoa"].isin(self.all_cancer).to_numpy()]
        v = v[HospitalizationBuilder.in_window(v, windows)]
        self.report.add(f"{self.view}_itens_janela_internacao", len(v))
        if v.empty:
            return self._empty_partials("window")
        keys = ["id_prestador", "cod_prod_med", "id_pessoa"]
        pm = v.groupby([*keys, "em_internacao"]).agg(custo=("custo", "sum"), n_itens=("custo", "size")).reset_index()
        general = pm.groupby(keys)[["custo", "n_itens"]].sum().reset_index()
        inside = pm["em_internacao"].to_numpy(dtype=bool)
        cuts = {"geral": general, "internado_na_internacao": pm[inside].drop(columns="em_internacao"),
                "internado_fora_internacao": pm[~inside].drop(columns="em_internacao")}
        by_cut = pd.concat([d.assign(recorte=c) for c, d in cuts.items() if len(d)], ignore_index=True)
        level = pd.concat([by_cut[by_cut["id_pessoa"].isin(ids).to_numpy()].assign(cancer=cancer)
                           for cancer, ids in self.cancer_groups.items()], ignore_index=True)
        return self._aggregate(level.assign(janela_meses=int(months)), "window")

    def dimensions(self, items):
        """Contagens para as dimensões: as de todos os pacientes (general_dimensions) e os números de cada
        prestador nos pacientes com câncer."""
        return {**general_dimensions(items), **self.cancer_dimensions(items)}

    def cancer_dimensions(self, items):
        """Os números de cada prestador nos pacientes com câncer (pacientes, itens, custo, procedimentos)."""
        valid = usable(items)
        c = valid[valid["id_pessoa"].isin(self.all_cancer).to_numpy()]
        g = c.groupby("id_prestador")
        return {"prov_numbers": pd.DataFrame({"n_pacientes": g["id_pessoa"].nunique(), "n_itens": g.size(),
                                              "custo_total": g["custo"].sum()}).reset_index(),
                "prov_procedures": c[["id_prestador", "cod_prod_med"]].drop_duplicates()}


class ProviderReducer:
    """Soma as parciais dos buckets e calcula a média, o desvio e a variabilidade entre prestadores."""

    def __init__(self, view):
        self.view = view

    @staticmethod
    def _sum(parts, keys, measures):
        parts = [p for p in parts if len(p)]
        if not parts:
            return pd.DataFrame(columns=[*keys, *measures])
        return pd.concat(parts, ignore_index=True).groupby(keys, dropna=False)[measures].sum().reset_index()

    def provider_procedure(self, parts, period):
        """Parciais -> PROVIDER_PROCEDURE_COLUMNS: custo médio por paciente e desvio (amostral, entre os
        pacientes do prestador; vazio com 1 paciente). Custo médio por paciente = custo médio por item x
        itens por paciente: as duas colunas dizem se a diferença entre prestadores é de preço ou de
        quantidade."""
        col = IMPACT_PERIOD_COLUMN[period]
        d = self._sum(parts, ["cancer", "recorte", "id_prestador", "cod_prod_med", col], PARTIAL_MEASURES)
        n = d["n_pacientes"].astype(float)
        mean = d["soma"] / n
        var = ((d["soma2"] - n * mean ** 2) / (n - 1)).where(n > 1)
        items = d["n_itens"].astype(float)
        d = d.assign(visao=self.view, custo_total=d["soma"], custo_medio_paciente=mean,
                     desvio_padrao_paciente=np.sqrt(var.clip(lower=0)),
                     custo_medio_item=(d["soma"] / items).where(items > 0), itens_por_paciente=items / n)
        return d[PROVIDER_PROCEDURE_COLUMNS[period]]

    def variability(self, pp, proc_parts, period):
        """O custo médio por paciente de cada prestador, comparado entre os prestadores do mesmo
        procedimento, período, câncer e recorte."""
        col = IMPACT_PERIOD_COLUMN[period]
        keys = ["cancer", "recorte", "cod_prod_med", col]
        if pp.empty:
            return pd.DataFrame(columns=VARIABILITY_COLUMNS[period])
        g = pp.groupby(keys)["custo_medio_paciente"]
        out = pd.DataFrame({"n_prestadores": g.size(), "media_entre_prestadores": g.mean(),
                            "mediana_entre_prestadores": g.median(), "desvio_entre_prestadores": g.std(),
                            "p10": g.quantile(0.1), "p90": g.quantile(0.9)})
        out["cv_entre_prestadores"] = out["desvio_entre_prestadores"] / out["media_entre_prestadores"]
        out["razao_p90_p10"] = (out["p90"] / out["p10"]).where(out["p10"] > 0)
        proc = self._sum(proc_parts, keys, ["n_pacientes", "custo"]).set_index(keys)
        out = out.join(proc.rename(columns={"custo": "custo_total"}))
        out["custo_medio_paciente"] = out["custo_total"] / out["n_pacientes"]
        return out.reset_index().assign(visao=self.view)[VARIABILITY_COLUMNS[period]]

    def providers(self, parts):
        """PROVIDER_COLUMNS: o tipo e a especialidade mais frequentes e os números nos pacientes com câncer."""
        cols = {c: self._sum([p[f"prov_{c}"] for p in parts if f"prov_{c}" in p], ["id_prestador", c], ["n"])
                for c in ("tipo_prestador", "especialidade")}
        ids = pd.Index(sorted(set(cols["tipo_prestador"]["id_prestador"]) | set(cols["especialidade"]["id_prestador"])),
                       name="id_prestador")
        out = pd.DataFrame(index=ids)
        for c, d in cols.items():
            out[c] = mode_by(d, "id_prestador", c)
        numbers = self._sum([p["prov_numbers"] for p in parts if "prov_numbers" in p], ["id_prestador"],
                            ["n_pacientes", "n_itens", "custo_total"])
        out = out.join(numbers.set_index("id_prestador"))
        pairs = [p["prov_procedures"] for p in parts if len(p.get("prov_procedures", ()))]
        if pairs:
            out["n_procedimentos"] = pd.concat(pairs).drop_duplicates().groupby("id_prestador").size()
        else:
            out["n_procedimentos"] = 0
        out[["n_pacientes", "n_itens", "n_procedimentos"]] = out[["n_pacientes", "n_itens", "n_procedimentos"]].fillna(0)
        out["custo_total"] = out["custo_total"].fillna(0.0)
        return out.reset_index().assign(visao=self.view)[PROVIDER_COLUMNS]

    def procedures(self, parts, categories):
        """PROCEDURE_COLUMNS_DIM: a descrição, o rótulo e o tipo mais frequentes de cada código, e quantas
        descrições diferentes ele tem (mais de 1 = o código foi usado para procedimentos distintos). `parts`
        pode juntar as visões: os códigos são os mesmos. A categoria vem do rótulo (`categories`)."""
        names = self._sum([p["procedure_names"] for p in parts if "procedure_names" in p], ["cod_prod_med", "procedimento", "rotulo", "tipo"], ["n"])
        out = pd.DataFrame({c: mode_by(names, "cod_prod_med", c) for c in ("procedimento", "rotulo", "tipo")})
        out["n_descricoes"] = names.dropna(subset=["procedimento"]).groupby("cod_prod_med")["procedimento"].nunique()
        out["n_descricoes"] = out["n_descricoes"].fillna(0).astype(int)
        out = add_category(out.rename_axis("cod_prod_med").reset_index(), categories)
        return out[PROCEDURE_COLUMNS_DIM]
