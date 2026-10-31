"""Tabela pacientes (1 linha por paciente): resumo dos eventos + pessoa, endereco,
drg e comorbidades + sentinela. Grupos:
    cancer           DRG de câncer + evento oncológico (tem sentinela_data)
    cancer_sem_data  DRG de câncer, sem evento oncológico
    onco_sem_drg     evento oncológico, sem DRG de câncer
    controle         nenhum dos dois"""
import re
import shutil

import pandas as pd

from ..config.armazenamento import LINHAS_POR_BLOCO, TABELAS_DETALHE, VIEWS_DETALHE
from .comorbidades import ConstrutorComorbidades
from .qualidade import ints, limpar_sentinelas, norm_txt


class ClassificadorCancerDRG:
    """Marca, em cada linha de DRG, a quais cânceres a descrição corresponde."""

    def __init__(self, cfg):
        self.padroes = {c: [re.compile(p) for p in ps] for c, ps in cfg.canceres_drg.items()}
        self.excluir = re.compile(cfg.excluir_drg)

    @property
    def tipos(self):
        return list(self.padroes)

    def _flags(self, txt):
        if not txt or self.excluir.search(txt):
            return {c: False for c in self.padroes}
        return {c: any(p.search(txt) for p in ps) for c, ps in self.padroes.items()}

    def marcar(self, drg, colunas=("dsc_drg_brasil", "dsc_drg_refinado")):
        out = pd.DataFrame(False, index=drg.index, columns=[f"cancer_{c}" for c in self.padroes])
        for col in colunas:
            if col not in drg.columns:
                continue
            txt = norm_txt(drg[col])
            mapa = {u: self._flags(u) for u in txt.unique()}
            for c in self.padroes:
                out[f"cancer_{c}"] |= txt.map(lambda u: mapa[u][c]).astype(bool)
        return out


class DetectorSentinela:
    def __init__(self, tipos):
        self.cols = [f"cancer_{c}" for c in tipos]

    def aplicar(self, pac):
        pac = pac.copy()
        for c in self.cols:
            pac[c] = pac[c].fillna(False).astype(bool) if c in pac else False
        pac["cancer_drg"] = pac[self.cols].any(axis=1)
        pac["tipo_cancer"] = pac[self.cols].apply(
            lambda r: "|".join(c.removeprefix("cancer_") for c in self.cols if r[c]), axis=1
        ).replace("", pd.NA).astype("string")

        tem_onco = pac["primeiro_onco_data"].notna()
        pac["sentinela_data"] = pac["primeiro_onco_data"].where(pac["cancer_drg"])
        pac["sentinela_evento"] = pac["primeiro_onco_evento"].where(pac["cancer_drg"])
        pac["grupo"] = "controle"
        pac.loc[tem_onco & ~pac["cancer_drg"], "grupo"] = "onco_sem_drg"
        pac.loc[pac["cancer_drg"] & ~tem_onco, "grupo"] = "cancer_sem_data"
        pac.loc[pac["cancer_drg"] & tem_onco, "grupo"] = "cancer"
        pac["grupo"] = pac["grupo"].astype("string")
        return pac


class Dimensao:
    view = ""
    colunas = []

    def __init__(self, fonte, relatorio):
        self.fonte, self.rel = fonte, relatorio

    def ler(self, colunas=None):
        if not self.fonte.existe(self.view):
            self.rel.somar(f"{self.view}_ausente", 1)
            return None
        df = self.fonte.ler_view(self.view, colunas or self.colunas)
        self.rel.somar(f"{self.view}_linhas_lidas", len(df))
        return df

    def por_pessoa(self, df):
        df = df.copy()
        df["id_pessoa"] = ints(df["id_pessoa"])
        ok = df["id_pessoa"].notna() & (df["id_pessoa"] > 0)
        self.rel.somar(f"{self.view}_chave_invalida", int((~ok).sum()))
        df = df[ok.to_numpy(dtype=bool)]
        df["id_pessoa"] = df["id_pessoa"].astype("int64")
        return df

    def construir(self):
        """1 linha por id_pessoa, ou None se a view não existir."""
        raise NotImplementedError


RENOMEAR = {"cod_tipo_sexo": "sexo", "dat_nascimento": "data_nascimento",
            "dsc_titularidade": "titularidade", "cod_tipo_produto": "produto",
            "dat_inclusao_cliente": "data_inclusao", "dat_exclusao_cliente": "data_exclusao",
            "ind_cliente_assistencial": "cliente_assistencial"}


class DimensaoPessoa(Dimensao):
    view = "pessoa"
    colunas = ["id_pessoa"] + list(RENOMEAR)

    def construir(self):
        df = self.ler()
        if df is None:
            return None
        df = self.por_pessoa(limpar_sentinelas(df))
        # A view repete a pessoa (mesmo contrato e carteirinha) como TITULAR e como DEPENDENTE:
        # em vez de escolher uma ao acaso, a titularidade lista todas ("DEPENDENTE | TITULAR").
        tit = (df.dropna(subset=["dsc_titularidade"]).drop_duplicates(["id_pessoa", "dsc_titularidade"])
               .sort_values(["id_pessoa", "dsc_titularidade"]).groupby("id_pessoa")["dsc_titularidade"])
        self.rel.somar("pessoa_titularidade_ambigua", int((tit.size() > 1).sum()))
        tit = tit.agg(" | ".join)
        df = df.sort_values("dat_inclusao_cliente", kind="stable", na_position="first")
        antes = len(df)
        df = df.drop_duplicates("id_pessoa", keep="last")        # vínculo mais recente
        self.rel.somar("pessoa_linhas_colapsadas", antes - len(df))
        df["dsc_titularidade"] = df["id_pessoa"].map(tit).astype("string")
        df = df.rename(columns=RENOMEAR)
        for c in ("data_nascimento", "data_inclusao", "data_exclusao"):
            if c in df:
                df[c] = pd.to_datetime(df[c], errors="coerce")
        return self.rel.remover_colunas(self.view, df, manter=("id_pessoa",))


class DimensaoEndereco(Dimensao):
    view = "endereco"
    colunas = ["id_pessoa", "nom_cidade", "cod_municipio_ibge", "ind_endereco_ativo"]

    def construir(self):
        df = self.ler()
        if df is None:
            return None
        df = self.por_pessoa(limpar_sentinelas(df))
        df["_ativo"] = df["ind_endereco_ativo"].eq("S")
        df = df.sort_values("_ativo", kind="stable").drop_duplicates("id_pessoa", keep="last")
        ibge = ints(df["cod_municipio_ibge"]).astype("string").str.zfill(7)
        out = pd.DataFrame({"id_pessoa": df["id_pessoa"],
                            "cidade": df["nom_cidade"].astype("string"),
                            "cod_municipio_ibge": ibge})
        return self.rel.remover_colunas(self.view, out, manter=("id_pessoa",))


class DimensaoDRG(Dimensao):
    view = "drg"
    colunas = ["id_pessoa", "dsc_drg_brasil", "dsc_drg_refinado", "qtd_dias_permanencia_real"]

    def __init__(self, fonte, relatorio, classificador):
        super().__init__(fonte, relatorio)
        self.classificador = classificador

    def construir(self):
        df = self.ler()
        if df is None:
            return None
        df = self.por_pessoa(limpar_sentinelas(df, numericas_menos_um=("qtd_dias_permanencia_real",)))
        flags = self.classificador.marcar(df)
        df = pd.concat([df, flags], axis=1)
        dias = pd.to_numeric(df["qtd_dias_permanencia_real"], errors="coerce")
        df["_dias"] = dias.where(dias >= 0)
        g = df.groupby("id_pessoa")
        out = pd.DataFrame({"n_internacoes_drg": g.size(),
                            "dias_internacao_total": g["_dias"].sum(min_count=1)})
        moda = (df.dropna(subset=["dsc_drg_brasil"])
                .groupby(["id_pessoa", "dsc_drg_brasil"]).size().rename("n").reset_index()
                .sort_values(["id_pessoa", "n"], ascending=[True, False], kind="stable")
                .drop_duplicates("id_pessoa").set_index("id_pessoa")["dsc_drg_brasil"])
        out["drg_mais_frequente"] = moda.astype("string")
        for c in flags.columns:
            out[c] = g[c].any()
        return out.reset_index()


class DimensaoComorbidades(Dimensao):
    """A view mistura comorbidades (dsc_origem = RCS: dsc_comorbidade + dat_evento) com programas de
    cuidado (dsc_origem = CUIDADO: só codigo/atributos, sem comorbidade). Só as primeiras contam."""
    view = "comorbidades"

    def _descritor(self):
        cols = self.fonte.colunas(self.view)
        if "dsc_comorbidade" in cols:
            return "dsc_comorbidade"
        return (next((c for c in cols if c.startswith("dsc_")), None)
                or next((c for c in cols if c.startswith("cod_")), None))

    def construir(self):
        if not self.fonte.existe(self.view):
            self.rel.somar(f"{self.view}_ausente", 1)
            return None
        desc = self._descritor()
        df = self.ler(["id_pessoa"] + ([desc] if desc else []))
        if df is None or df.empty:
            self.rel.somar(f"{self.view}_vazia", 1)
            return None
        df = self.por_pessoa(limpar_sentinelas(df))
        if not desc:
            return pd.DataFrame({"n_comorbidades": df.groupby("id_pessoa").size()}).reset_index()
        # linha sem comorbidade ("NAO SE APLICA" -> nulo) é programa de cuidado, não conta
        com = df.dropna(subset=[desc]).astype({desc: "string"})
        self.rel.somar(f"{self.view}_linhas_sem_comorbidade", len(df) - len(com))
        com = com.drop_duplicates(["id_pessoa", desc]).sort_values(["id_pessoa", desc])
        g = com.groupby("id_pessoa")[desc]
        out = pd.DataFrame({"n_comorbidades": g.size(), "comorbidades": g.agg("; ".join).astype("string")})
        return out.reset_index()


class ConstrutorPacientes:
    def __init__(self, fonte, cfg, relatorio):
        self.rel = relatorio
        self.classificador = ClassificadorCancerDRG(cfg)
        self.dim_drg = DimensaoDRG(fonte, relatorio, self.classificador)
        self.dim_outras = {"pessoa": DimensaoPessoa(fonte, relatorio),
                           "endereco": DimensaoEndereco(fonte, relatorio),
                           "comorbidades": DimensaoComorbidades(fonte, relatorio)}

    @staticmethod
    def _base(resumo, drg):
        """Quem tem evento + quem tem DRG de câncer sem evento (para não sumir)."""
        base = resumo.copy()
        if drg is not None:
            flags = [c for c in drg if c.startswith("cancer_")]
            cancer = drg.loc[drg[flags].any(axis=1), ["id_pessoa"]]
            base = pd.concat([base, cancer[~cancer["id_pessoa"].isin(base["id_pessoa"])]],
                             ignore_index=True)
        base["id_pessoa"] = base["id_pessoa"].astype("int64")
        base["n_eventos"] = base["n_eventos"].fillna(0).astype("int64")
        return base

    def _juntar(self, base, nome, tab):
        if tab is None:
            return base
        base = base.merge(tab, on="id_pessoa", how="left")
        sem = base[tab.columns.drop("id_pessoa")].isna().all(axis=1)
        self.rel.somar(f"pacientes_sem_{nome}", int(sem.sum()))
        return base

    def montar(self, resumo_eventos):
        drg = self.dim_drg.construir()
        base = self._base(resumo_eventos, drg)
        base = self._juntar(base, "pessoa", self.dim_outras["pessoa"].construir())
        base = self._juntar(base, "endereco", self.dim_outras["endereco"].construir())
        base = self._juntar(base, "drg", drg)
        base = self._juntar(base, "comorbidades", self.dim_outras["comorbidades"].construir())
        if "n_comorbidades" in base:
            base["n_comorbidades"] = base["n_comorbidades"].fillna(0).astype("int64")

        pac = DetectorSentinela(self.classificador.tipos).aplicar(base)
        if "data_nascimento" in pac:
            # anos completos: só faz aniversário no dia (83 anos e 5 meses = 83)
            nasc, sent = pac["data_nascimento"], pac["sentinela_data"]
            antes = (nasc.dt.month > sent.dt.month) | ((nasc.dt.month == sent.dt.month) & (nasc.dt.day > sent.dt.day))
            pac["idade_no_sentinela"] = (sent.dt.year - nasc.dt.year - antes.astype(int)).astype("Int64")
        for g, n in pac["grupo"].value_counts().items():
            self.rel.somar(f"grupo_{g}", n)
        return pac.sort_values("id_pessoa").reset_index(drop=True)


def _tabelas_detalhe(view, df):
    """Linhas da view -> {nome da tabela em detalhes/: tabela}. pessoa, endereco e drg vão como
    vieram; comorbidades vira duas tabelas limpas (comorbidades e programas de cuidado)."""
    return ConstrutorComorbidades().tabelas(df) if view == "comorbidades" else {view: df}


def gravar_detalhes(fonte, layout, n_buckets, relatorio):
    """Tabelas de detalhe de cada paciente, particionadas por paciente (como os eventos), para
    a consulta de um paciente ler só o seu bucket."""
    for nome_tabela in TABELAS_DETALHE:
        for b in range(n_buckets):
            shutil.rmtree(layout.detalhe_bucket(nome_tabela, b), ignore_errors=True)
    for view in VIEWS_DETALHE:
        if not fonte.existe(view):
            continue
        for nome, df in fonte.pedacos(view):
            if df.empty or "id_pessoa" not in df:
                continue
            df = limpar_sentinelas(df)
            df["id_pessoa"] = ints(df["id_pessoa"])
            df = df[(df["id_pessoa"].notna() & (df["id_pessoa"] > 0)).to_numpy(dtype=bool)]
            df["id_pessoa"] = df["id_pessoa"].astype("int64")
            for nome_tabela, tabela in _tabelas_detalhe(view, df).items():
                for b, parte in tabela.groupby(tabela["id_pessoa"] % n_buckets):
                    pasta = layout.detalhe_bucket(nome_tabela, b)
                    pasta.mkdir(parents=True, exist_ok=True)
                    parte.sort_values("id_pessoa", kind="stable").to_parquet(
                        pasta / f"{nome}.parquet", index=False, row_group_size=LINHAS_POR_BLOCO)
                relatorio.somar(f"detalhe_{nome_tabela}_linhas", len(tabela))
