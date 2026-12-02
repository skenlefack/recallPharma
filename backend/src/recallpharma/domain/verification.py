"""Tâches de vérification d'une AMM : cycle de vie (D3, RG-03, CT-REF-08) et ancienneté de vérification (RG-13,
CT-VAL-05).

Une tâche se déduit de l'état de l'AMM à la date demandée : échéance dépassée sans renouvellement connu, ou échéance
prévue d'une suspension dépassée sans levée. Elle naît le lendemain de l'échéance et dure tant que la situation reste
à confirmer : elle se clôt par la publication de ce que l'autorité a décidé (renouvellement, renouvellement en
instance, retrait, levée ou prolongation de la suspension). À défaut, une fiche non revérifiée depuis plus que le délai
de la juridiction (180 jours par défaut) appelle une revérification, que sa publication clôt. Calculée, une tâche suit
la date de test sans tâche planifiée ; une AMM n'en porte qu'une, la plus urgente.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from recallpharma.domain.model import EventType, Jurisdiction, MarketingAuthorisation, Status
from recallpharma.domain.status import compute_status, effective_expiry, visible_events


class Reason(StrEnum):
    EXPIRED = "échéance dépassée"
    SUSPENSION_DUE = "échéance de la suspension dépassée"
    REVERIFICATION_DUE = "revérification due"


@dataclass(frozen=True, slots=True)
class VerificationTask:
    authorisation_id: str
    reason: Reason
    since: date  # premier jour où la tâche existe
    message: str


def verification_task(ma: MarketingAuthorisation, jurisdiction: Jurisdiction, as_of: date) -> VerificationTask | None:
    status = compute_status(ma, jurisdiction, as_of)
    events = visible_events(ma, as_of)
    if status is Status.EXPIRED_TO_CONFIRM:
        expiry = effective_expiry(ma, jurisdiction, events).date
        assert expiry is not None
        return VerificationTask(
            ma.id,
            Reason.EXPIRED,
            expiry + timedelta(days=1),
            f"Échéance du {expiry.isoformat()} dépassée sans renouvellement connu : confirmer auprès de l'autorité "
            "le renouvellement ou l'expiration (RG-03).",
        )
    if status is Status.SUSPENDED:
        suspension = max((e for e in events if e.type is EventType.SUSPENSION), key=lambda e: e.effective_date)
        if suspension.end_date is not None and suspension.end_date < as_of:
            return VerificationTask(
                ma.id,
                Reason.SUSPENSION_DUE,
                suspension.end_date + timedelta(days=1),
                f"Suspension prévue jusqu'au {suspension.end_date.isoformat()}, sans levée connue : confirmer auprès "
                "de l'autorité la levée ou la prolongation.",
            )
    if status is Status.WITHDRAWN:
        return None  # état final : plus rien à revérifier
    due = ma.last_verified_at + timedelta(days=jurisdiction.reverification_days)
    if due >= as_of:
        return None
    lapsed = ma.last_verified_at + timedelta(days=jurisdiction.expiry_days)
    detail = (
        f"vérification échue depuis le {lapsed.isoformat()}, niveau de preuve D"
        if lapsed < as_of
        else f"niveau de preuve B jusqu'au {lapsed.isoformat()}, D ensuite"
    )
    return VerificationTask(
        ma.id,
        Reason.REVERIFICATION_DUE,
        due + timedelta(days=1),
        f"Dernière vérification le {ma.last_verified_at.isoformat()} : revérifier la fiche auprès de la source "
        f"officielle ({detail}, RG-13).",
    )
