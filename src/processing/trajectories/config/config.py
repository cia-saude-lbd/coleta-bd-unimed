"""Configuration of both processings in one class: paths, period and rules. What differs between
clinical and cost (view, output folder, which items) comes from PROCESSINGS.

    Config()                    clinical: requisitante -> events, in TRAJETORIAS_PASTA
    Config("cost")              cost: requisitante -> procedures and cost, in PROCEDIMENTOS_PASTA

The rules are saved in manifesto.json/_regras.json with the keys of the first version (in
Portuguese, see SAVED_KEYS): the same rules give the same signature, so existing processings
stay valid."""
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
load_dotenv(ROOT / ".env")       # DATA_DIR, TRAJETORIAS_PASTA, PROCEDIMENTOS_PASTA; exported vars win


@dataclass(frozen=True)
class Processing:
    name: str              # clinical | cost
    items: str             # folder of the rows in <output>/ (also what they are called)
    folder: str            # default output folder
    env: str               # environment variable with the output folder
    view: str              # utilization view turned into rows
    item_types: tuple      # item types kept (empty = all)
    item_types_key: str    # key of item_types in the saved rules


PROCESSINGS = {
    "clinical": Processing("clinical", "eventos", "trajetorias", "TRAJETORIAS_PASTA", "requisitante",
                           rules.CLINICAL_ITEM_TYPES, "tipos_evento"),
    "cost": Processing("cost", "procedimentos", "procedimentos", "PROCEDIMENTOS_PASTA", "requisitante",
                       rules.COST_ITEM_TYPES, "tipos_item"),
}


def resolve_views_base(view="requisitante"):
    """VIEWS_BASE/DATA_DIR (env) -> server -> <repo>/data -> sibling repo -> sample."""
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
    """<env> (environment variable), else data/processamento/[amostra/]<folder>.
    Running on the sample never overwrites the real processing."""
    p = PROCESSINGS[processing]
    if os.getenv(p.env):
        return Path(os.getenv(p.env)).expanduser()
    root = ROOT / "data" / "processamento"
    if "amostra" in Path(views_base).parts:
        root = root / "amostra"
    return root / p.folder


@dataclass
class Config:
    processing: str = "clinical"                 # key of PROCESSINGS
    views_base: Path = None                      # None -> resolve_views_base(view)
    output: Path = None                          # None -> default_output(...)
    view_items: str = None                       # None -> the processing's view
    start_date: str = "2015-01-01"               # filters dat_atendimento
    end_date: str = "2025-12-31"
    n_buckets: int = 16
    format_version: int = FORMAT_VERSION
    item_types: tuple = None                     # None -> the processing's item types

    procedure_groups: list = field(default_factory=lambda: list(rules.PROCEDURE_GROUPS))
    oncology_pattern: str = rules.ONCOLOGY_PATTERN
    oncology_exclude: str = rules.ONCOLOGY_EXCLUDE
    oncology_specialties: str = rules.ONCOLOGY_SPECIALTIES
    drg_cancers: dict = field(default_factory=lambda: dict(rules.DRG_CANCERS))
    drg_exclude: str = rules.DRG_EXCLUDE
    cid_cancers: dict = field(default_factory=lambda: dict(rules.CID_CANCERS))
    cid_any_cancer: str = rules.CID_ANY_CANCER
    cid_views: tuple = rules.CID_VIEWS

    # If any of these changed, the saved rows (events/procedures) are no longer valid: --force.
    ITEM_FIELDS: ClassVar[tuple] = ("view_items", "start_date", "end_date", "n_buckets", "procedure_groups",
                                    "oncology_pattern", "oncology_exclude", "oncology_specialties", "item_types")
    # If only these changed, rebuilding patients and details is enough (--patients-only).
    PATIENT_FIELDS: ClassVar[tuple] = ("drg_cancers", "drg_exclude", "cid_cancers", "cid_any_cancer", "cid_views")
    SAVED_KEYS: ClassVar[dict] = {
        "view_items": "view_itens", "start_date": "data_inicio", "end_date": "data_fim",
        "n_buckets": "n_buckets", "format_version": "versao_formato",
        "procedure_groups": "grupos_procedimento", "oncology_pattern": "padrao_oncologico",
        "oncology_exclude": "excluir_oncologico", "oncology_specialties": "especialidades_oncologicas",
        "drg_cancers": "canceres_drg", "drg_exclude": "excluir_drg", "cid_cancers": "canceres_cid",
        "cid_any_cancer": "cancer_cid_qualquer", "cid_views": "views_cid",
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

    def to_json(self):
        d = self.rules_dict()
        d.update(nome_itens=self.items_name, base_views=str(self.views_base), saida=str(self.output),
                 assinatura=self.signature())
        return d
