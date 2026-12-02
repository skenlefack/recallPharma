"""Versions des attributs d'une AMM (EXF-REF-07) : écrites à chaque publication, relues par la fiche."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from recallpharma.db import models as m
from recallpharma.domain.history import Version, version_at


def snapshot(row: m.Authorisation) -> dict[str, Any]:
    return {
        "ma_number": row.ma_number,
        "procedure": row.procedure,
        "holder": row.holder,
        "manufacturer": row.manufacturer,
        "dispensing_condition": row.dispensing_condition,
        "grant_date": row.grant_date.isoformat(),
        "expiry_date": row.expiry_date.isoformat() if row.expiry_date else None,
        "expiry_is_computed": row.expiry_is_computed,
        "renewal_pending": row.renewal_pending,
    }


def record_version(
    session: Session,
    row: m.Authorisation,
    valid_from: date,
    proposal_id: int | None = None,
    recorded_at: datetime | None = None,
) -> None:
    """Ajoute l'état actuel de la ligne comme version valable à partir de `valid_from`."""
    session.add(
        m.AuthorisationVersion(
            authorisation_id=row.id,
            valid_from=valid_from,
            values=snapshot(row),
            proposal_id=proposal_id,
            **({"recorded_at": recorded_at} if recorded_at else {}),
        )
    )


def versions(session: Session, authorisation_id: str) -> list[Version]:
    rows = session.scalars(
        select(m.AuthorisationVersion)
        .where(m.AuthorisationVersion.authorisation_id == authorisation_id)
        .order_by(m.AuthorisationVersion.id)
    )
    return [Version(r.valid_from, r.recorded_at, r.values, r.proposal_id) for r in rows]


def spc_in_force(row: m.Authorisation, day: date, known_at: date | None = None) -> m.SpcVersion | None:
    """RCP en vigueur le jour `day`, tel que connu le jour `known_at` (CT-REF-05) : une version datée plus tard ne
    s'applique pas encore, la précédente reste celle de la fiche et des calculs."""
    return version_at(row.spc_versions, day, known_at)
