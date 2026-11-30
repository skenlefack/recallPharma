"""Paramètres en vigueur à une date : versions approuvées lues en base, appliquées par le domaine (EXF-ADM-04)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from recallpharma.db import models as m
from recallpharma.domain.parameters import Change, ChangeState, Effective, effective


def approved_changes(session: Session) -> list[Change]:
    rows = session.scalars(
        select(m.ParameterChange)
        .where(m.ParameterChange.state == ChangeState.APPROVED.value)
        .order_by(m.ParameterChange.decided_at, m.ParameterChange.id)
    )
    return [Change(r.key, r.jurisdiction, r.value, r.effective_from, i) for i, r in enumerate(rows)]


def effective_at(session: Session, as_of: date) -> Effective:
    return effective(approved_changes(session), session.scalars(select(m.Jurisdiction.code)), as_of)
