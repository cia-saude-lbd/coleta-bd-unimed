"""View comorbidades -> duas tabelas limpas por paciente (detalhes/comorbidades e detalhes/programas).

A view (não documentada no dicionário) mistura duas coisas, separadas por dsc_origem:
  RCS      comorbidades: dsc_comorbidade, dat_evento (data clínica), dsc_classificacao (OURO/PRATA/BRONZE)
  CUIDADO  programas de cuidado: codigo + atributos (JSON), sem comorbidade nem data clínica
data_atualizacao é só a data de carga do registro e não é usada. O nº de processo judicial
(NumeroProcesso, nos atributos) não é gravado."""
import json
import re

import pandas as pd

from ..config.armazenamento import COLUNAS_COMORBIDADE, COLUNAS_PROGRAMA


def _coluna(df, nome):
    return df[nome] if nome in df else pd.Series(pd.NA, index=df.index, dtype="object")


class ConstrutorComorbidades:
    # chaves do JSON `atributos` dos programas
    CHAVES_DATA = ("DatAtendimento", "DataEntrada", "DataMarcacao", "DatPrimeiroCid", "DataDocumento",
                   "DataAbertura")
    CHAVES_FORA = ("NumeroProcesso",)
    CHAVES_USADAS = {"COD_CID", "Identificador", "ComLesao", "Categoria", "DataLesao", "FonteLesao",
                     "ParticipaAD", *CHAVES_DATA, *CHAVES_FORA}
    RE_CID = re.compile(r"[A-Z]\d{2,3}")

    def tabelas(self, df):
        """Linhas da view -> {nome da tabela em detalhes/: tabela}."""
        return {"comorbidades": self.comorbidades(df), "programas": self.programas(df)}

    def comorbidades(self, df):
        """Linhas com comorbidade (origem RCS) -> id_pessoa, data, comorbidade, classificacao,
        sem repetidas."""
        com = df[_coluna(df, "dsc_comorbidade").notna()]
        out = pd.DataFrame({
            "id_pessoa": com["id_pessoa"],
            "data": pd.to_datetime(_coluna(com, "dat_evento"), errors="coerce").dt.normalize(),
            "comorbidade": _coluna(com, "dsc_comorbidade").astype("string"),
            "classificacao": _coluna(com, "dsc_classificacao").astype("string"),
        })
        out = out.drop_duplicates().sort_values(["id_pessoa", "data"], kind="stable")
        return out[COLUNAS_COMORBIDADE].reset_index(drop=True)

    def programas(self, df):
        """Linhas sem comorbidade (programas de cuidado, origem CUIDADO) -> id_pessoa, programa e
        o JSON `atributos` aberto: data, cid, lesão de órgão-alvo, atenção domiciliar e o resto."""
        prog = df[_coluna(df, "dsc_comorbidade").isna() & _coluna(df, "codigo").notna()]
        linhas = [self._programa(pid, programa, self._json(atributos))
                  for pid, programa, atributos in zip(prog["id_pessoa"], _coluna(prog, "codigo"),
                                                       _coluna(prog, "atributos"))]
        out = pd.DataFrame(linhas, columns=COLUNAS_PROGRAMA)
        for c in ("data", "data_lesao"):
            out[c] = pd.to_datetime(out[c], errors="coerce")
        for c in ("programa", "cid", "lesao_orgao_alvo", "categoria_lesao", "atencao_domiciliar", "outros"):
            out[c] = out[c].astype("string")
        return out.sort_values(["id_pessoa", "data", "programa"], kind="stable").reset_index(drop=True)

    def _programa(self, pid, programa, a):
        cid = a.get("COD_CID") or a.get("Identificador")
        return {
            "id_pessoa": pid,
            "programa": programa,
            "data": next((a[k] for k in self.CHAVES_DATA if a.get(k)), None),
            "cid": cid.strip() if isinstance(cid, str) and self.RE_CID.fullmatch(cid.strip()) else None,
            "lesao_orgao_alvo": {"true": "sim", "false": "não"}.get(str(a.get("ComLesao")).lower()),
            "categoria_lesao": a.get("Categoria"),
            "data_lesao": a.get("DataLesao"),
            "atencao_domiciliar": a.get("ParticipaAD"),
            "outros": "; ".join(f"{k}: {v}" for k, v in a.items() if k not in self.CHAVES_USADAS) or None,
        }

    @staticmethod
    def _json(texto):
        try:
            d = json.loads(texto)
            return d if isinstance(d, dict) else {}
        except (TypeError, ValueError):
            return {}
