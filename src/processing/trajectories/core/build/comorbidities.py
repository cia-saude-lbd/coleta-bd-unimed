"""View comorbidades -> duas tabelas limpas por paciente (detalhes/comorbidades e detalhes/programas).

A view (não documentada no dicionário de dados) mistura duas coisas, separadas por dsc_origem:
  RCS      comorbidades: dsc_comorbidade, dat_evento (data clínica), dsc_classificacao (OURO/PRATA/BRONZE)
  CUIDADO  programas de cuidado: codigo + atributos (JSON), sem comorbidade nem data clínica
data_atualizacao é só a data de carga do registro e não é usada. O número do processo judicial
(NumeroProcesso, nos atributos) não é gravado."""
import json
import re

import pandas as pd

from trajectories.config.storage import COMORBIDITY_COLUMNS, PROGRAM_COLUMNS


def _column(df, name):
    return df[name] if name in df else pd.Series(pd.NA, index=df.index, dtype="object")


class ComorbidityBuilder:
    # chaves do JSON `atributos` dos programas
    DATE_KEYS = ("DatAtendimento", "DataEntrada", "DataMarcacao", "DatPrimeiroCid", "DataDocumento",
                 "DataAbertura")
    DROPPED_KEYS = ("NumeroProcesso",)
    USED_KEYS = {"COD_CID", "Identificador", "ComLesao", "Categoria", "DataLesao", "FonteLesao",
                 "ParticipaAD", *DATE_KEYS, *DROPPED_KEYS}
    RE_CID = re.compile(r"[A-Z]\d{2,3}")

    def tables(self, df):
        """Linhas da view -> {nome da tabela em detalhes/: tabela}."""
        return {"comorbidades": self.comorbidities(df), "programas": self.programs(df)}

    def comorbidities(self, df):
        """Linhas com comorbidade (origem RCS) -> id_pessoa, data, comorbidade, classificacao,
        sem repetições."""
        com = df[_column(df, "dsc_comorbidade").notna()]
        out = pd.DataFrame({
            "id_pessoa": com["id_pessoa"],
            "data": pd.to_datetime(_column(com, "dat_evento"), errors="coerce").dt.normalize(),
            "comorbidade": _column(com, "dsc_comorbidade").astype("string"),
            "classificacao": _column(com, "dsc_classificacao").astype("string"),
        })
        out = out.drop_duplicates().sort_values(["id_pessoa", "data"], kind="stable")
        return out[COMORBIDITY_COLUMNS].reset_index(drop=True)

    def programs(self, df):
        """Linhas sem comorbidade (programas de cuidado, origem CUIDADO) -> id_pessoa, programa e
        o JSON `atributos` aberto: data, cid, lesão de órgão-alvo, atenção domiciliar e o resto."""
        prog = df[_column(df, "dsc_comorbidade").isna() & _column(df, "codigo").notna()]
        rows = [self._program(pid, program, self._json(attributes))
                for pid, program, attributes in zip(prog["id_pessoa"], _column(prog, "codigo"),
                                                    _column(prog, "atributos"))]
        out = pd.DataFrame(rows, columns=PROGRAM_COLUMNS)
        for c in ("data", "data_lesao"):
            out[c] = pd.to_datetime(out[c], errors="coerce")
        for c in ("programa", "cid", "lesao_orgao_alvo", "categoria_lesao", "atencao_domiciliar", "outros"):
            out[c] = out[c].astype("string")
        return out.sort_values(["id_pessoa", "data", "programa"], kind="stable").reset_index(drop=True)

    def _program(self, pid, program, a):
        cid = a.get("COD_CID") or a.get("Identificador")
        return {
            "id_pessoa": pid,
            "programa": program,
            "data": next((a[k] for k in self.DATE_KEYS if a.get(k)), None),
            "cid": cid.strip() if isinstance(cid, str) and self.RE_CID.fullmatch(cid.strip()) else None,
            "lesao_orgao_alvo": {"true": "sim", "false": "não"}.get(str(a.get("ComLesao")).lower()),
            "categoria_lesao": a.get("Categoria"),
            "data_lesao": a.get("DataLesao"),
            "atencao_domiciliar": a.get("ParticipaAD"),
            "outros": "; ".join(f"{k}: {v}" for k, v in a.items() if k not in self.USED_KEYS) or None,
        }

    @staticmethod
    def _json(text):
        try:
            d = json.loads(text)
            return d if isinstance(d, dict) else {}
        except (TypeError, ValueError):
            return {}
