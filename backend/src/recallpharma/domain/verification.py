"""Tâches de vérification nées du cycle de vie d'une AMM (D3, RG-03, CT-REF-08).

Une tâche se déduit de l'état de l'AMM à la date demandée : échéance dépassée sans renouvellement connu, ou échéance
prévue d'une suspension dépassée sans levée. Elle naît le lendemain de l'échéance et dure tant que la situation reste
à confirmer : elle se clôt par la publication de ce que l'autorité a décidé (renouvellement, renouvellement en
instance, retrait, levée ou prolongation de la suspension). Calculée, elle suit la date de test sans tâche planifiée.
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
    return None
