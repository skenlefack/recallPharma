"""Contrat de l'API v1 (OpenAPI 3.1 généré par FastAPI)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class BannerOut(BaseModel):
    rule: str
    level: str
    text: str


class EvidenceOut(BaseModel):
    level: str
    label: str
    missing_for_a: str | None


class JurisdictionOut(BaseModel):
    code: str
    name: str
    kind: str
    timezone: str
    members: list[str]


class SubstanceOut(BaseModel):
    id: str
    inn_name: str
    synonyms: list[str] = []
    cas_number: str | None = None
    atcvet_code: str | None
    is_antimicrobial: bool = False
    antimicrobial_class: str | None = None
    who_category: str | None
    who_list_version: str | None = None  # D3 M8 : version de la liste qui a fixé la catégorie
    woah_category: str | None
    woah_list_version: str | None = None


class AtcvetLevelOut(BaseModel):
    code: str
    label: str


class SubstanceSheet(SubstanceOut):
    """Fiche d'une substance (EXF-REF-01, EXF-AMR-01, CT-AMR-01) : codes, synonymes, classement antimicrobien avec la
    version de chaque liste, et AMM publiées qui la contiennent."""

    atcvet_label: str | None
    atcvet_edition: str | None
    atcvet_levels: list[AtcvetLevelOut]  # groupes ATCvet qui contiennent le code, du plus large au plus fin
    woah_label: str | None
    banners: list[BannerOut]  # RG-20 : bandeau dû à la catégorie de l'OMS
    authorisations: int  # AMM publiées dont le produit contient la substance


class SubstanceIn(BaseModel):
    inn_name: str = Field(min_length=2, max_length=200)
    synonyms: list[str] = Field(default=[], max_length=30)
    cas_number: str | None = Field(None, max_length=20)
    atcvet_code: str | None = Field(None, max_length=10)
    is_antimicrobial: bool = False
    antimicrobial_class: str | None = Field(None, max_length=200)
    who_category: str | None = None
    who_list_version: str | None = Field(None, max_length=50)
    woah_category: str | None = None
    woah_list_version: str | None = Field(None, max_length=50)


class SubstanceUpdate(SubstanceIn):
    reason: str = Field(min_length=5, max_length=500)  # RG-33 : motif obligatoire pour une modification


class ActiveQuantityOut(BaseModel):
    """RG-31 : teneur × contenance, telle que déclarée sur l'étiquette ; `notice` explique un calcul impossible."""

    substance: str
    as_labelled: Decimal | None
    unit: str | None
    notice: str | None


class PresentationOut(BaseModel):
    id: int
    container: str
    pack_size_value: Decimal
    pack_size_unit: str
    quantities: list[ActiveQuantityOut]


class PresentationIn(BaseModel):
    container: str = Field(min_length=2, max_length=100)
    pack_size_value: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    pack_size_unit: str = Field(min_length=1, max_length=30)
    reason: str | None = Field(None, max_length=500)


class ProductRow(BaseModel):
    """Produit et ses présentations, pour le back-office du référentiel."""

    id: str
    name: str
    designation: str
    presentations: list[PresentationOut]


class AssessmentOut(BaseModel):
    """Ce que tout canal doit afficher avec une AMM : statut calculé, preuve, bandeaux (RG-03, RG-14, RG-15)."""

    status: str
    expiry_date: date | None
    expiry_is_computed: bool
    mentions: list[str]
    evidence: EvidenceOut
    banners: list[BannerOut]


class SearchHit(BaseModel):
    authorisation_id: str
    public_id: str  # EXD-02 : identifiant lisible et stable, à citer
    ma_number: str
    jurisdiction: str
    applies_to_requested: bool  # RG-05 : faux = AMM étrangère, affichée comme telle
    product_id: str
    product_name: str
    designation: str
    holder: str
    substances: list[str]
    assessment: AssessmentOut


class CategoryOut(BaseModel):
    code: str
    label: str
    description: str
    count: int  # AMM publiées dont au moins une substance relève de la catégorie


class SearchResult(BaseModel):
    query: str
    category: str | None = None
    jurisdiction: str | None
    species: str | None = None
    form: str | None = None
    status: str | None = None
    applicable_only: bool = False
    as_of: date
    hits: list[SearchHit]
    notice: str | None = None  # RG-16 quand aucune AMM ne vaut dans la juridiction demandée


class FormFamilyOut(BaseModel):
    code: str
    label: str


class SearchFiltersOut(BaseModel):
    species: list[str]
    forms: list[FormFamilyOut]
    statuses: list[str]


class ComponentOut(BaseModel):
    substance: str
    substance_id: str | None = None  # ouvre la fiche de la substance
    atcvet_code: str | None = None
    strength_as_stated: str
    strength_value: Decimal | None
    strength_unit: str | None
    strength_basis: str | None
    who_category: str | None
    woah_category: str | None


class EventOut(BaseModel):
    type: str
    decision_date: date
    effective_date: date
    end_date: date | None
    reason: str | None


class WithdrawalOut(BaseModel):
    species: str
    commodity: str
    route: str | None
    dose_condition: str | None
    kind: str
    value: Decimal | None
    unit: str | None


class SpcOut(BaseModel):
    version_label: str
    valid_from: date  # date d'effet de cette version (CT-REF-05)
    languages: list[str]
    posology: str | None
    contraindications: list[str]
    withdrawal_periods: list[WithdrawalOut]
    restrictions: list[dict[str, str | None]]


class SpcVersionRef(BaseModel):
    """Une version du RCP : les anciennes restent consultables à une date antérieure (CT-REF-05)."""

    version_label: str
    valid_from: date
    recorded_at: datetime
    shown: bool  # version affichée sur la fiche, en vigueur au `as_of`


class SourceOut(BaseModel):
    nature: str
    title: str
    document_date: date
    latest_edition: bool


class FieldSourceOut(BaseModel):
    """Source d'une donnée de la fiche (CT-RCH-03) : document, page, date de vérification et niveau de preuve."""

    field: str
    label: str
    document_id: int | None
    title: str | None
    nature: str | None
    document_date: date | None
    page: int | None
    zone: str | None
    file_available: bool  # le document déposé s'ouvre à la page citée
    verified_at: date
    evidence: EvidenceOut


class AlertOut(BaseModel):
    id: str
    type: str
    level: str
    jurisdictions: list[str]
    authorisation_ids: list[str]
    batch_numbers: list[str]
    unlisted_product: str | None
    published_at: date
    closed_at: date | None
    text: str


class ChangeOut(BaseModel):
    """Modification d'un attribut de l'AMM (EXF-REF-07) : valeur avant, valeur après, date d'effet, enregistrement."""

    field: str
    label: str
    before: str | bool | None
    after: str | bool | None
    valid_from: date
    recorded_at: datetime


class ProductSheet(BaseModel):
    """Fiche en cinq vues : identité, réglementation, RCP, preuves, alertes (M04)."""

    authorisation_id: str
    public_id: str  # EXD-02
    as_of: date
    known_at: date | None
    identity: dict[str, str | list[str] | None]
    components: list[ComponentOut]
    presentations: list[PresentationOut] = []  # EXF-REF-03, quantité de substance active calculée (RG-31)
    jurisdiction: JurisdictionOut
    valid_in: list[JurisdictionOut] = []  # RG-05 : la juridiction d'une AMM nationale, les membres d'une communautaire
    regulation: dict[str, str | int | bool | date | None]
    events: list[EventOut]
    assessment: AssessmentOut
    spc: SpcOut | None
    spc_notice: str | None  # RG-06
    spc_versions: list[SpcVersionRef] = []
    source: SourceOut | None
    provenance: list[FieldSourceOut] = []  # une entrée par donnée critique (RG-09, RG-14)
    history: list[ChangeOut] = []  # modifications des attributs, connues au `known_at` (EXF-REF-07)
    alerts: list[AlertOut]


class WithdrawalRequest(BaseModel):
    species: str
    commodity: str
    production_category: str | None = Field(
        default=None, description="Catégorie de production (RG-17) ; « autre » : hors des catégories interdites"
    )
    route: str | None = None
    last_administration: datetime = Field(description="Avec fuseau horaire, ex. 2027-09-07T14:30:00+01:00")
    water_temperature_c: Decimal | None = Field(default=None, gt=0)


class WithdrawalResponse(BaseModel):
    outcome: str
    message: str
    earliest: datetime | None
    formula: str | None
    timezone: str
    period: WithdrawalOut | None  # absent si l'usage est interdit sans délai enregistré pour cette denrée
    banners: list[BannerOut] = []  # RG-17


class UseCheckRequest(BaseModel):
    species: str
    production_category: str | None = None
    commodity: str | None = None


class UseCheckResponse(BaseModel):
    prohibited: bool
    banners: list[BannerOut]
    categories: list[str]  # catégories de production interdites pour cette espèce, à proposer au choix


class BatchCheckRequest(BaseModel):
    authorisation_id: str
    batch_number: str = Field(min_length=1, max_length=64)


class BatchCheckResponse(BaseModel):
    answer: str
    notice: str
    alert_ids: list[str]
