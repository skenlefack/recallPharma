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
    atcvet_code: str | None
    who_category: str | None
    woah_category: str | None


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
