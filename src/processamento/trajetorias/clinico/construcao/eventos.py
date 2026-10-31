"""Linhas da view requisitante -> eventos rotulados e deduplicados. Cada descarte e
duplicata é contado no RelatorioQualidade (qualidade.json)."""
import re

import pandas as pd

from ..config import regras
from ..config.armazenamento import CHAVE, COLUNAS_EVENTO, COLUNAS_RESUMO
from .qualidade import ints, limpar_sentinelas, norm_txt

COLUNAS_FONTE = ["id_pessoa_cliente", "id_solic", "dat_atendimento", "cod_prod_med",
                 "dsc_prod_med", "dsc_tipo_prod_med", "nom_especialidade_prestador_req",
                 "dsc_tipo_atendimento", "vlr_unid_proced", "id_pessoa_prestador_req",
                 "cod_tipo_registro"]


class Rotulador:
    """Item faturado -> rótulo do evento (regras em regras.py). As regex rodam uma vez
    por descrição distinta (milhares), não por linha (milhões)."""

    def __init__(self, cfg):
        self.regras = [(re.compile(p), rotulo) for p, rotulo in cfg.grupos_procedimento]
        self.re_onco = re.compile(cfg.padrao_oncologico)
        self.re_nao_onco = re.compile(cfg.excluir_oncologico)
        self.re_esp_onco = re.compile(cfg.especialidades_oncologicas)
        self.esp_vazias = set(regras.ESPECIALIDADES_VAZIAS)

    def _regra(self, txt):
        for padrao, rotulo in self.regras:
            if padrao.search(txt):
                return rotulo
        return None

    def rotular(self, procedimento, tipo, especialidade):
        proc = norm_txt(procedimento)
        base = proc.map({u: self._regra(u) for u in proc.unique()})
        tipo_n = norm_txt(tipo)
        esp = norm_txt(especialidade)

        eh_consulta = base.eq("consulta") | tipo_n.eq("CONSULTA")
        esp_ok = ~esp.isin(self.esp_vazias)
        consulta = ("consulta: " + esp.str.lower()).where(esp_ok, "consulta")

        outros = ("outros: " + tipo_n.str.lower()).where(tipo_n.ne(""), "outros")
        rot = base.where(base.notna(), outros)
        return rot.where(~eh_consulta, consulta).astype("string")

    def oncologico(self, procedimento, especialidade):
        proc = norm_txt(procedimento)
        esp = norm_txt(especialidade)
        p = proc.map({u: bool(self.re_onco.search(u)) and not self.re_nao_onco.search(u)
                      for u in proc.unique()})
        e = esp.map({u: bool(self.re_esp_onco.search(u)) for u in esp.unique()})
        return (p | e).astype(bool)


def _col(df, nome):
    return df[nome] if nome in df.columns else pd.Series(pd.NA, index=df.index, dtype="string")


class ConstrutorEventos:
    def __init__(self, cfg, relatorio):
        self.cfg = cfg
        self.rel = relatorio
        self.rotulador = Rotulador(cfg)
        self.tipos = {t.upper() for t in cfg.tipos_evento}
        self.ini = pd.Timestamp(cfg.data_inicio)
        self.fim = pd.Timestamp(cfg.data_fim) + pd.Timedelta(days=1)

    def construir(self, bruto, competencia):
        r = self.rel
        r.somar("linhas_lidas", len(bruto))

        df = bruto.drop_duplicates()
        r.somar("dup_linhas_identicas", len(bruto) - len(df))

        pid = ints(df["id_pessoa_cliente"])
        ok = (pid.notna() & (pid > 0)).to_numpy(dtype=bool)        # -1 = paciente desconhecido
        r.somar("descartado_paciente_invalido", (~ok).sum())
        df, pid = df[ok], pid[ok]

        sent = df["dat_atendimento"].astype("string").str.strip().str.startswith(regras.SENT_DATA_PREFIXOS)
        ok = (~sent.fillna(False)).to_numpy(dtype=bool)          # 1900-01-01 / 9999-12-31
        r.somar("descartado_data_sentinela", (~ok).sum())
        df, pid = df[ok], pid[ok]

        data = pd.to_datetime(df["dat_atendimento"], errors="coerce")
        ok = data.notna().to_numpy()
        r.somar("descartado_data_invalida", (~ok).sum())
        df, pid, data = df[ok], pid[ok], data[ok]
        ok = ((data >= self.ini) & (data < self.fim)).to_numpy()
        r.somar("descartado_fora_periodo", (~ok).sum())
        df, pid, data = df[ok], pid[ok], data[ok]

        txt = limpar_sentinelas(df[[c for c in ("dsc_prod_med", "dsc_tipo_prod_med",
                                                "nom_especialidade_prestador_req",
                                                "dsc_tipo_atendimento", "cod_tipo_registro",
                                                "cod_prod_med") if c in df.columns]])
        proc, tipo, esp = (_col(txt, "dsc_prod_med"), _col(txt, "dsc_tipo_prod_med"),
                           _col(txt, "nom_especialidade_prestador_req"))
        onco = self.rotulador.oncologico(proc, esp)

        manter = (tipo.fillna("").str.upper().isin(self.tipos) | onco).to_numpy(dtype=bool)
        r.somar("descartado_item_nao_clinico", (~manter).sum())

        vlr = pd.to_numeric(_col(df, "vlr_unid_proced"), errors="coerce")
        solic = ints(_col(df, "id_solic"))
        ev = pd.DataFrame({
            "id_pessoa": pid.astype("int64"),
            "data": data.dt.normalize(),
            "id_solic": solic.where(solic > 0),                       # -1 = sem solicitação
            "cod_prod_med": _col(txt, "cod_prod_med").astype("string"),
            "procedimento": proc.astype("string"),
            "tipo": tipo.astype("string"),
            "especialidade": esp.astype("string"),
            "tipo_atendimento": _col(txt, "dsc_tipo_atendimento").astype("string"),
            "rotulo": self.rotulador.rotular(proc, tipo, esp),
            "oncologico": onco,
            "valor_unitario": vlr.where(vlr > 0),                     # -1 = não informado
            "id_prestador": ints(_col(df, "id_pessoa_prestador_req")),
            "tipo_registro": _col(txt, "cod_tipo_registro").astype("string"),
            "competencia_mes": str(competencia),
        })[manter].reset_index(drop=True)

        n_linhas = ev.groupby(CHAVE, dropna=False)["id_pessoa"].transform("size")
        repetido = ev.duplicated(CHAVE, keep="first")
        ev["n_linhas"] = n_linhas.astype("int64")
        ev = ev[~repetido.to_numpy()]
        r.somar("dup_eventos_colapsados", int(repetido.sum()))
        r.somar("eventos_gerados", len(ev))
        return ev[COLUNAS_EVENTO].reset_index(drop=True)


def deduplicar_entre_competencias(ev, relatorio):
    """Mesmo evento faturado em mais de uma competência: fica o da 1ª."""
    ev = ev.sort_values(["competencia_mes"], kind="stable")
    repetido = ev.duplicated(CHAVE, keep="first")
    relatorio.somar("dup_entre_competencias", int(repetido.sum()))
    return ev[~repetido.to_numpy()].sort_values(["id_pessoa", "data", "rotulo"], kind="stable")


def resumo_por_paciente(ev):
    if ev.empty:
        return pd.DataFrame(columns=COLUNAS_RESUMO)
    g = ev.groupby("id_pessoa")
    res = pd.DataFrame({
        "n_eventos": g.size(),
        "n_dias_com_evento": g["data"].nunique(),
        "primeiro_evento": g["data"].min(),
        "ultimo_evento": g["data"].max(),
        "valor_total": g["valor_unitario"].sum(min_count=1),
    })
    onco = (ev[ev["oncologico"]].sort_values(["id_pessoa", "data"], kind="stable")
            .drop_duplicates("id_pessoa").set_index("id_pessoa"))
    res["primeiro_onco_data"] = onco["data"]
    res["primeiro_onco_evento"] = onco["rotulo"]
    return res.reset_index()
