"""Alertes nées du cycle de vie d'une AMM (D3, EXF-ALR-01, CT-REF-08).

Une suspension, un retrait ou une interdiction publiés créent une alerte rouge ; une levée de suspension clôt l'alerte
de suspension encore ouverte. Les alertes saisies à la main (rappels de lots, produits falsifiés) restent dans
l'administration.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from recallpharma.db import models as m
from recallpharma.db.audit import record
from recallpharma.domain.model import TERMINAL_EVENTS, EventType

SUSPENSION_ALERT = "suspension d'AMM"
WITHDRAWAL_ALERT = "retrait d'AMM"


def next_alert_id(session: Session) -> str:
    numbers = [int(i.split("-")[1]) for i in session.scalars(select(m.SafetyNotice.id)) if i.startswith("alr-")]
    return f"alr-{max(numbers, default=0) + 1:03d}"


def lifecycle_alerts(
    session: Session, row: m.Authorisation, events: list[m.RegulatoryEvent], actor: str, proposal_id: int
) -> None:
    """Alertes des événements que la publication de la proposition vient d'ajouter à l'AMM."""
    reason = f"Publication de la proposition #{proposal_id}"
    for e in sorted(events, key=lambda e: e.effective_date):
        kind = EventType(e.type)
        if kind is EventType.SUSPENSION_LIFTED:
            _close_suspensions(session, row, e, actor, reason)
            continue
        if kind is EventType.SUSPENSION:
            alert_type, text = SUSPENSION_ALERT, "Suspension"
        elif kind in TERMINAL_EVENTS:
            alert_type, text = WITHDRAWAL_ALERT, "Retrait" if kind is not EventType.BAN else "Interdiction"
        else:
            continue
        alert = m.SafetyNotice(
            id=next_alert_id(session),
            type=alert_type,
            level="rouge",
            # Une AMM communautaire vaut dans chaque État membre : l'alerte y est publiée aussi (RG-05).
            jurisdictions=sorted({row.jurisdiction_code, *row.jurisdiction.members}),
            authorisation_ids=[row.id],
            published_at=e.effective_date,
            text=f"{text} de l'AMM {row.ma_number} de {row.product.name} dans {row.jurisdiction.name} "
            f"à compter du {e.effective_date.isoformat()}" + (f" : {e.reason}." if e.reason else "."),
        )
        session.add(alert)
        session.flush()
        record(
            session,
            actor=actor,
            action="alert.published",
            object_type="alert",
            object_id=alert.id,
            after={"type": alert.type, "authorisation_id": row.id, "published_at": alert.published_at.isoformat()},
            reason=reason,
        )


def _close_suspensions(
    session: Session, row: m.Authorisation, lift: m.RegulatoryEvent, actor: str, reason: str
) -> None:
    open_alerts = session.scalars(
        select(m.SafetyNotice).where(
            m.SafetyNotice.type == SUSPENSION_ALERT,
            m.SafetyNotice.authorisation_ids.contains([row.id]),
            m.SafetyNotice.closed_at.is_(None),
            m.SafetyNotice.published_at <= lift.effective_date,
        )
    )
    for alert in open_alerts:
        alert.closed_at = lift.effective_date
        record(
            session,
            actor=actor,
            action="alert.closed",
            object_type="alert",
            object_id=alert.id,
            before={"closed_at": None},
            after={"closed_at": alert.closed_at.isoformat()},
            reason=reason,
        )
