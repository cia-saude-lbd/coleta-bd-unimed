"""Configuração: caminhos, período e regras do processamento."""
import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from . import regras
from .armazenamento import VERSAO_FORMATO

RAIZ = Path(__file__).resolve().parents[4]
load_dotenv(RAIZ / ".env")       # DATA_DIR, TRAJETORIAS_PASTA; o que já está exportado prevalece


def resolver_base_views():
    """VIEWS_BASE/DATA_DIR (env) -> servidor -> <repo>/data -> repo irmão -> amostra."""
    cands = [os.getenv("VIEWS_BASE"), os.getenv("DATA_DIR"),
             "/data/predicao-custo/views",
             RAIZ / "data",
             RAIZ.parent / "unimed-cia-saude" / "data",
             RAIZ / "data" / "amostra" / "lim_10000"]
    for c in cands:
        if c and (Path(c).expanduser() / "requisitante").exists():
            return Path(c).expanduser().resolve()
    return (RAIZ / "data").resolve()


def saida_padrao(base_views):
    """TRAJETORIAS_PASTA (env), senão data/processamento/[amostra/]trajetorias.
    Rodar na amostra nunca sobrescreve o processamento real."""
    if os.getenv("TRAJETORIAS_PASTA"):
        return Path(os.getenv("TRAJETORIAS_PASTA")).expanduser()
    raiz = RAIZ / "data" / "processamento"
    if "amostra" in Path(base_views).parts:
        raiz = raiz / "amostra"
    return raiz / "trajetorias"


@dataclass
class Config:
    base_views: Path = field(default_factory=resolver_base_views)
    saida: Path = None                      # None -> saida_padrao(base_views)
    view_eventos: str = "requisitante"
    data_inicio: str = "2015-01-01"         # filtra dat_atendimento
    data_fim: str = "2025-12-31"
    n_buckets: int = 16
    versao_formato: int = VERSAO_FORMATO

    tipos_evento: tuple = regras.TIPOS_EVENTO
    grupos_procedimento: list = field(default_factory=lambda: list(regras.GRUPOS_PROCEDIMENTO))
    padrao_oncologico: str = regras.PADRAO_ONCOLOGICO
    excluir_oncologico: str = regras.EXCLUIR_ONCOLOGICO
    especialidades_oncologicas: str = regras.ESPECIALIDADES_ONCOLOGICAS
    canceres_drg: dict = field(default_factory=lambda: dict(regras.CANCERES_DRG))
    excluir_drg: str = regras.EXCLUIR_DRG

    def __post_init__(self):
        self.base_views = Path(self.base_views).expanduser().resolve()
        self.saida = Path(self.saida) if self.saida else saida_padrao(self.base_views)

    # Entram na assinatura: mudou algum, o processamento salvo não vale mais.
    _CAMPOS_REGRA = ("view_eventos", "data_inicio", "data_fim", "n_buckets", "versao_formato",
                     "tipos_evento", "grupos_procedimento", "padrao_oncologico",
                     "excluir_oncologico", "especialidades_oncologicas", "canceres_drg", "excluir_drg")

    def regras_dict(self):
        d = asdict(self)
        return {k: d[k] for k in self._CAMPOS_REGRA}

    def assinatura(self):
        txt = json.dumps(self.regras_dict(), sort_keys=True, default=str)
        return hashlib.sha1(txt.encode("utf-8")).hexdigest()[:12]

    def para_json(self):
        d = self.regras_dict()
        d.update(base_views=str(self.base_views), saida=str(self.saida),
                 assinatura=self.assinatura())
        return d
