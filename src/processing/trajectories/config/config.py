"""Configuração dos processamentos numa classe só: caminhos, período e regras. O que difere entre
eles (view, pasta de saída, quais itens) vem de PROCESSINGS.

    Config()                    clinical: requisitante -> eventos, em TRAJETORIAS_PASTA
    Config("cost")              cost: requisitante -> procedimentos e custo, em CUSTOS_PASTA
    Config("impact")            impact: procedimentos do custo -> impacto dos prestadores, em IMPACTOS_PASTA

As regras são gravadas em manifesto.json/_regras.json com as chaves da primeira versão (em
português, ver SAVED_KEYS): as mesmas regras dão a mesma assinatura, então os processamentos
existentes continuam válidos."""
import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv

from trajectories.config import rules
from trajectories.config.storage import FORMAT_VERSION

ROOT = Path(__file__).resolve().parents[4]
load_dotenv(ROOT / ".env")       # DATA_DIR, TRAJETORIAS_PASTA, CUSTOS_PASTA; vars exportadas vencem


@dataclass(frozen=True)
class Processing:
    name: str              # clinical | cost
    items: str             # pasta das linhas em <output>/ (também é como elas se chamam)
    folder: str            # pasta de saída padrão
    env: str               # variável de ambiente com a pasta de saída
    view: str              # view de utilização transformada em linhas
    item_types: tuple      # tipos de item mantidos (vazio = todos)
    item_types_key: str    # chave de item_types nas regras gravadas


PROCESSINGS = {
    "clinical": Processing("clinical", "eventos", "trajetorias", "TRAJETORIAS_PASTA", "requisitante",
                           rules.CLINICAL_ITEM_TYPES, "tipos_evento"),
    "cost": Processing("cost", "procedimentos", "custos", "CUSTOS_PASTA", "requisitante",
                       rules.COST_ITEM_TYPES, "tipos_item"),
    # Profissional: os procedimentos do custo já processado (requisitante). Instituição: lê a view do
    # recebedor (storage.INSTITUTION_VIEW).
    "impact": Processing("impact", "itens", "impactos", "IMPACTOS_PASTA", "requisitante",
                         rules.COST_ITEM_TYPES, "tipos_item"),
}


def resolve_views_base(view="requisitante"):
    """VIEWS_BASE/DATA_DIR (env) -> servidor -> <repo>/data -> repo irmão -> amostra."""
    candidates = [os.getenv("VIEWS_BASE"), os.getenv("DATA_DIR"),
                  "/data/predicao-custo/views",
                  ROOT / "data",
                  ROOT.parent / "unimed-cia-saude" / "data",
                  ROOT / "data" / "amostra" / "lim_10000"]
    for c in candidates:
        if c and (Path(c).expanduser() / view).exists():
            return Path(c).expanduser().resolve()
    return (ROOT / "data").resolve()


def default_output(views_base, processing="clinical"):
    """<env> (variável de ambiente), senão data/processamento/[amostra/]<folder>.
    Rodar na amostra nunca sobrescreve o processamento real."""
    p = PROCESSINGS[processing]
    if os.getenv(p.env):
        return Path(os.getenv(p.env)).expanduser()
    root = ROOT / "data" / "processamento"
    if "amostra" in Path(views_base).parts:
        root = root / "amostra"
    return root / p.folder


@dataclass
class Config:
    processing: str = "clinical"                 # chave de PROCESSINGS
    views_base: Path = None                      # None -> resolve_views_base(view)
    output: Path = None                          # None -> default_output(...)
    view_items: str = None                       # None -> a view do processamento
    start_date: str = "2015-01-01"               # filtra dat_atendimento
    end_date: str = "2025-12-31"
    n_buckets: int = 16
    format_version: int = FORMAT_VERSION
    item_types: tuple = None                     # None -> os tipos de item do processamento

    procedure_groups: list = field(default_factory=lambda: list(rules.PROCEDURE_GROUPS))
    unmatched_by_type: dict = field(default_factory=lambda: dict(rules.UNMATCHED_BY_TYPE))
    oncology_pattern: str = rules.ONCOLOGY_PATTERN
    oncology_exclude: str = rules.ONCOLOGY_EXCLUDE
    oncology_specialties: str = rules.ONCOLOGY_SPECIALTIES
    drg_cancers: dict = field(default_factory=lambda: dict(rules.DRG_CANCERS))
    drg_exclude: str = rules.DRG_EXCLUDE
    cid_cancers: dict = field(default_factory=lambda: dict(rules.CID_CANCERS))
    cid_any_cancer: str = rules.CID_ANY_CANCER
    cid_views: tuple = rules.CID_VIEWS
    hospitalization_locations: tuple = rules.HOSPITALIZATION_LOCATIONS     # só o impact
    hospitalization_gap_days: int = rules.HOSPITALIZATION_GAP_DAYS
    hospitalization_window_months: int = rules.HOSPITALIZATION_WINDOW_MONTHS
    label_categories: dict = field(default_factory=lambda: dict(rules.LABEL_CATEGORIES))
    # Inflação do custo (só cost): fora da assinatura; gravada em inflacao.parquet e no manifesto
    # (`main.py cost inflation`). inflation_index=None: sem correção (custo = preço de tabela).
    inflation_index: str = rules.INFLATION_INDEX
    inflation_base_month: str = rules.INFLATION_BASE_MONTH

    # Regras do impact (fora da assinatura do clinical e do cost: mudar estas não reprocessa os dois).
    IMPACT_FIELDS: ClassVar[tuple] = ("hospitalization_locations", "hospitalization_gap_days",
                                      "hospitalization_window_months")
    # Categorias dos rótulos (os 3 processamentos): também fora da assinatura. Só reescrevem a coluna
    # `categoria` (main.py <processamento> categories); o processamento completo já grava a coluna.
    CATEGORY_FIELDS: ClassVar[tuple] = ("label_categories",)
    # Inflação do custo: também fora da assinatura. Só refaz o custo corrigido (main.py cost inflation).
    INFLATION_FIELDS: ClassVar[tuple] = ("inflation_index", "inflation_base_month")
    # Se algum destes mudou, as linhas gravadas (eventos/procedimentos) deixam de valer: --force.
    ITEM_FIELDS: ClassVar[tuple] = ("view_items", "start_date", "end_date", "n_buckets", "procedure_groups",
                                    "unmatched_by_type", "oncology_pattern", "oncology_exclude", "oncology_specialties", "item_types")
    # Se só estes mudaram, basta refazer pacientes e detalhes (--patients-only).
    PATIENT_FIELDS: ClassVar[tuple] = ("drg_cancers", "drg_exclude", "cid_cancers", "cid_any_cancer", "cid_views")
    SAVED_KEYS: ClassVar[dict] = {
        "view_items": "view_itens", "start_date": "data_inicio", "end_date": "data_fim",
        "n_buckets": "n_buckets", "format_version": "versao_formato",
        "procedure_groups": "grupos_procedimento", "unmatched_by_type": "sem_regra_por_tipo",
        "oncology_pattern": "padrao_oncologico",
        "oncology_exclude": "excluir_oncologico", "oncology_specialties": "especialidades_oncologicas",
        "drg_cancers": "canceres_drg", "drg_exclude": "excluir_drg", "cid_cancers": "canceres_cid",
        "cid_any_cancer": "cancer_cid_qualquer", "cid_views": "views_cid",
        "hospitalization_locations": "locais_internacao", "hospitalization_gap_days": "folga_dias_internacao",
        "hospitalization_window_months": "janela_meses_internacao",
        "label_categories": "categorias_rotulo",
        "inflation_index": "indice", "inflation_base_month": "mes_base",
    }

    def __post_init__(self):
        spec = self.spec
        self.view_items = self.view_items or spec.view
        self.item_types = spec.item_types if self.item_types is None else tuple(self.item_types)
        self.views_base = Path(self.views_base or resolve_views_base(self.view_items)).expanduser().resolve()
        self.output = Path(self.output) if self.output else default_output(self.views_base, self.processing)

    @property
    def spec(self):
        return PROCESSINGS[self.processing]

    @property
    def items_name(self):
        return self.spec.items

    def saved_key(self, name):
        return self.spec.item_types_key if name == "item_types" else self.SAVED_KEYS[name]

    def _saved(self, names):
        d = asdict(self)
        return {self.saved_key(k): d[k] for k in names}

    def rules_dict(self):
        return self._saved((*self.ITEM_FIELDS, *self.PATIENT_FIELDS, "format_version"))

    def item_rules(self):
        return self._saved(self.ITEM_FIELDS)

    def signature(self):
        txt = json.dumps(self.rules_dict(), sort_keys=True, default=str)
        return hashlib.sha1(txt.encode("utf-8")).hexdigest()[:12]

    def impact_rules(self):
        """Regras do impact, com as chaves gravadas (em português)."""
        return self._saved(self.IMPACT_FIELDS)

    def category_rules(self):
        """Categorias dos rótulos, com as chaves gravadas (em português)."""
        return self._saved(self.CATEGORY_FIELDS)

    def inflation_rules(self):
        """Inflação do custo, com as chaves gravadas (em português)."""
        return self._saved(self.INFLATION_FIELDS)

    def to_json(self):
        d = self.rules_dict()
        d.update(nome_itens=self.items_name, base_views=str(self.views_base), saida=str(self.output),
                 assinatura=self.signature())
        return d
