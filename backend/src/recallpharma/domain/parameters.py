"""Paramètres modifiables sans livraison de code (EXF-ADM-04, CU-37, CT-ADM-04).

Tout changement crée une version, porte une date d'effet et n'a d'effet qu'après l'approbation d'un second
administrateur fonctionnel, distinct de celui qui l'a proposé (D3 : « sous double contrôle »).
Fonctions pures : la persistance est faite par la couche base.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Any

from recallpharma.domain.banners import DEFAULT_TEXTS, BannerTexts
from recallpharma.domain.curation import Actor, Role, WorkflowError, check_scope
from recallpharma.domain.model import Jurisdiction


class ChangeState(StrEnum):
    PENDING = "en attente d'approbation"
    APPROVED = "approuvé"
    REJECTED = "rejeté"


@dataclass(frozen=True, slots=True)
class ParameterDef:
    key: str
    label: str
    rule: str
    kind: str  # « jours », « texte », « années » ou « substances »
    default: int | str | None  # None : valeur propre à chaque juridiction (référentiel chargé)
    per_jurisdiction: bool = False
    minimum: int = 0
    maximum: int = 0


def _text(key: str, field: str, label: str, rule: str) -> ParameterDef:
    return ParameterDef(key, label, rule, "texte", getattr(DEFAULT_TEXTS, field))


PARAMETERS: tuple[ParameterDef, ...] = (
    ParameterDef(
        "reverification_days",
        "Délai de revérification d'une fiche (jours)",
        "RG-13",
        "jours",
        Jurisdiction("", "", "", "", None).reverification_days,
        per_jurisdiction=True,
        minimum=30,
        maximum=730,
    ),
    # Règles de la juridiction (EXF-REG-01, CT-REG-06) : sans version approuvée, la valeur chargée avec la juridiction.
    ParameterDef(
        "validity_years",
        "Durée de validité d'une AMM (années ; 0 : illimitée)",
        "RG-04",
        "années",
        None,
        per_jurisdiction=True,
        minimum=0,
        maximum=50,
    ),
    ParameterDef(
        "banned_substances",
        "Substances interdites dans la juridiction (DCI, liste communiquée)",
        "RG-19",
        "substances",
        None,
        per_jurisdiction=True,
    ),
    _text("banner.do_not_dispense", "do_not_dispense", "Consigne des bandeaux de suspension et de retrait", "RG-15"),
    _text("banner.renewal_pending", "renewal_pending", "Bandeau « renouvellement en instance »", "RG-03"),
    _text("banner.expired_to_confirm", "expired_to_confirm", "Bandeau « expirée, à confirmer »", "RG-03"),
    _text("banner.unverifiable", "unverifiable", "Bandeau « non vérifiable »", "RG-03"),
    _text("banner.not_authorised_here", "not_authorised_here", "Mention « non vérifié comme autorisé ici »", "RG-16"),
)
BY_KEY = {p.key: p for p in PARAMETERS}
_TEXT_FIELDS = {p.key: p.key.removeprefix("banner.") for p in PARAMETERS if p.kind == "texte"}
TEXT_LENGTH = (10, 500)


@dataclass(frozen=True, slots=True)
class Change:
    """Version approuvée d'un paramètre."""

    key: str
    jurisdiction: str | None
    value: Any
    effective_from: date
    sequence: int  # ordre d'approbation : à date d'effet égale, la plus récente l'emporte


@dataclass(frozen=True, slots=True)
class Effective:
    """Valeurs en vigueur à une date ; chaque dictionnaire ne porte que les juridictions qu'un changement touche."""

    texts: BannerTexts
    reverification_days: dict[str, int]
    validity_years: dict[str, int | None] = field(default_factory=dict)  # None : durée illimitée
    banned_substances: dict[str, frozenset[str]] = field(default_factory=dict)

    def jurisdiction(self, j: Jurisdiction) -> Jurisdiction:
        if j.code in self.reverification_days:
            j = replace(j, reverification_days=self.reverification_days[j.code])
        if j.code in self.validity_years:
            j = replace(j, validity_years=self.validity_years[j.code])
        if j.code in self.banned_substances:
            # Une liste versionnée est une liste communiquée, même vide.
            j = replace(j, banned_substances=self.banned_substances[j.code], banned_list_communicated=True)
        return j


DEFAULTS = Effective(DEFAULT_TEXTS, {})


def value_at(changes: Iterable[Change], key: str, jurisdiction: str | None, as_of: date) -> Any:
    """Valeur en vigueur à `as_of` : la dernière version approuvée dont la date d'effet est passée, sinon le défaut."""
    applicable = [c for c in changes if c.key == key and c.jurisdiction == jurisdiction and c.effective_from <= as_of]
    if not applicable:
        return BY_KEY[key].default
    return max(applicable, key=lambda c: (c.effective_from, c.sequence)).value


def effective(changes: Iterable[Change], jurisdictions: Iterable[str], as_of: date) -> Effective:
    changes = list(changes)
    jurisdictions = list(jurisdictions)
    texts = BannerTexts(**{field: value_at(changes, key, None, as_of) for key, field in _TEXT_FIELDS.items()})
    days = {
        j: int(v)
        for j in jurisdictions
        if (v := value_at(changes, "reverification_days", j, as_of)) != BY_KEY["reverification_days"].default
    }
    validity = {
        j: (None if int(v) == 0 else int(v))
        for j in jurisdictions
        if (v := value_at(changes, "validity_years", j, as_of)) is not None
    }
    banned = {
        j: frozenset(v) for j in jurisdictions if (v := value_at(changes, "banned_substances", j, as_of)) is not None
    }
    return Effective(texts, days, validity, banned)


def _require_functional_admin(actor: Actor) -> None:
    if not actor.has(Role.FUNCTIONAL_ADMIN):
        raise WorkflowError("forbidden", "Paramétrage réservé à l'administrateur fonctionnel")


def check_proposal(
    actor: Actor,
    key: str,
    jurisdiction: str | None,
    value: Any,
    effective_from: date,
    today: date,
    known_substances: Collection[str] = (),
) -> int | str | list[str]:
    """Contrôle d'une proposition ; rend la valeur normalisée."""
    _require_functional_admin(actor)
    definition = BY_KEY.get(key)
    if definition is None:
        raise WorkflowError("unknown_parameter", f"Paramètre inconnu : {key}")
    if definition.per_jurisdiction != (jurisdiction is not None):
        raise WorkflowError(
            "invalid_parameter",
            "Ce paramètre se règle par juridiction" if definition.per_jurisdiction else "Paramètre commun à toutes",
        )
    check_scope(actor, jurisdiction)
    if effective_from < today:
        raise WorkflowError("invalid_parameter", "La date d'effet ne peut pas être passée")
    if definition.kind in ("jours", "années"):
        unit = definition.kind
        if isinstance(value, bool) or not isinstance(value, int | str) or not str(value).strip().isdigit():
            raise WorkflowError("invalid_parameter", f"Nombre de {unit} attendu")
        number = int(value)
        if not definition.minimum <= number <= definition.maximum:
            raise WorkflowError("invalid_parameter", f"Entre {definition.minimum} et {definition.maximum} {unit}")
        return number
    if definition.kind == "substances":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise WorkflowError("invalid_parameter", "Liste de dénominations communes attendue")
        ids = sorted({v.strip() for v in value if v.strip()})
        unknown = [v for v in ids if v not in known_substances]
        if unknown:
            raise WorkflowError("invalid_parameter", "Substance inconnue : " + ", ".join(unknown))
        return ids
    text = " ".join(str(value).split())
    if not TEXT_LENGTH[0] <= len(text) <= TEXT_LENGTH[1]:
        raise WorkflowError("invalid_parameter", f"Texte de {TEXT_LENGTH[0]} à {TEXT_LENGTH[1]} caractères")
    return text


def check_decision(
    actor: Actor, state: ChangeState, proposed_by: str, jurisdiction: str | None, approve: bool, reason: str | None
) -> ChangeState:
    """Second approbateur : un autre administrateur fonctionnel ; un rejet est motivé."""
    _require_functional_admin(actor)
    if state is not ChangeState.PENDING:
        raise WorkflowError("invalid_state", f"Changement déjà {state.value}")
    if actor.id == proposed_by:
        raise WorkflowError("same_person", "L'approbation revient à un second administrateur fonctionnel")
    check_scope(actor, jurisdiction)
    if not approve and not (reason and reason.strip()):
        raise WorkflowError("reason_required", "Un rejet doit être motivé")
    return ChangeState.APPROVED if approve else ChangeState.REJECTED
