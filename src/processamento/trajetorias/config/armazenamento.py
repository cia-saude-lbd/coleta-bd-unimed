"""O que o processamento grava e onde — contrato entre a construção e a consulta.

    <saida>/
      eventos/bucket=BB.parquet     1 linha por evento (colunas padronizadas)
      pacientes.parquet             1 linha por paciente (resumo + dimensões + sentinela)
      detalhes/<tabela>/bucket=BB/  por paciente: pessoa, endereco, drg (linhas originais das views),
                                    comorbidades e programas (a view comorbidades, limpa e separada)
      qualidade.json                o que foi descartado/colapsado/removido
      manifesto.json                regras usadas, competências, totais
      _regras.json                  assinatura das regras do último processamento
      _staging/bucket=BB/YYYY-MM.parquet   eventos por mês (intermediário)
      _staging/_meses/YYYY-MM.json         relatório do mês = marcador de "feito"
      _cache/                       pré-cálculos da consulta (ex.: base do Sankey); pode apagar
"""
from dataclasses import dataclass
from pathlib import Path


# Mudou o que é gravado (não as regras)? Suba a versão: o pipeline exige --forcar.
VERSAO_FORMATO = 5

VIEWS_DETALHE = ("pessoa", "endereco", "drg", "comorbidades")                # views lidas
TABELAS_DETALHE = ("pessoa", "endereco", "drg", "comorbidades", "programas")  # o que fica em detalhes/

COLUNAS_COMORBIDADE = ["id_pessoa", "data", "comorbidade", "classificacao"]
COLUNAS_PROGRAMA = ["id_pessoa", "programa", "data", "cid", "lesao_orgao_alvo", "categoria_lesao",
                    "data_lesao", "atencao_domiciliar", "outros"]

# Blocos (row groups) pequenos + arquivo ordenado por id_pessoa: ler 1 paciente lê 1 bloco.
LINHAS_POR_BLOCO = 65_536

CHAVE = ["id_pessoa", "data", "id_solic", "cod_prod_med"]   # identifica um evento

COLUNAS_EVENTO = ["id_pessoa", "data", "id_solic", "cod_prod_med", "procedimento", "tipo",
                  "especialidade", "tipo_atendimento", "rotulo", "oncologico",
                  "valor_unitario", "id_prestador", "tipo_registro", "n_linhas",
                  "competencia_mes"]

COLUNAS_RESUMO = ["id_pessoa", "n_eventos", "n_dias_com_evento", "primeiro_evento",
                  "ultimo_evento", "valor_total", "primeiro_onco_data", "primeiro_onco_evento"]


@dataclass(frozen=True)
class LayoutSaida:
    raiz: Path

    @property
    def dir_eventos(self):
        return self.raiz / "eventos"

    @property
    def dir_staging(self):
        return self.raiz / "_staging"

    @property
    def dir_meses(self):
        return self.dir_staging / "_meses"

    @property
    def pacientes(self):
        return self.raiz / "pacientes.parquet"

    @property
    def qualidade(self):
        return self.raiz / "qualidade.json"

    @property
    def manifesto(self):
        return self.raiz / "manifesto.json"

    @property
    def regras(self):
        return self.raiz / "_regras.json"

    def detalhe_bucket(self, view, b):
        return self.raiz / "detalhes" / view / f"bucket={int(b):02d}"

    def eventos_bucket(self, b):
        return self.dir_eventos / f"bucket={int(b):02d}.parquet"

    def staging_bucket(self, b):
        return self.dir_staging / f"bucket={int(b):02d}"

    def cache(self, nome):
        return self.raiz / "_cache" / nome

    def marcador_mes(self, ym):
        return self.dir_meses / f"{ym}.json"

    @staticmethod
    def bucket_de(id_pessoa, n_buckets):
        return int(id_pessoa) % int(n_buckets)
