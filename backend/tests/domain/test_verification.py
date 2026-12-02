"""Tâches de vérification du cycle de vie (D3, RG-03, CT-REF-08)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

from recallpharma.domain.model import EventType
from recallpharma.domain.verification import Reason, verification_task
from tests.domain.test_rules import PA, ev, ma


def test_a_task_appears_the_day_after_expiry_and_not_before() -> None:
    a = ma()  # échéance le 2027-09-07, vérifiée le 2027-08-01
    assert verification_task(a, PA, date(2027, 9, 6)) is None
    assert verification_task(a, PA, date(2027, 9, 7)) is None
    task = verification_task(a, PA, date(2027, 9, 8))
    assert task is not None and task.reason is Reason.EXPIRED and task.since == date(2027, 9, 8)
    assert "2027-09-07" in task.message


def test_only_the_authority_decision_closes_the_task() -> None:
    # Revérifiée après l'échéance, sans décision connue : toujours à confirmer.
    assert verification_task(ma(last_verified_at=date(2027, 9, 10)), PA, date(2027, 9, 20)) is not None
    assert verification_task(ma(renewal_pending=True), PA, date(2027, 9, 20)) is None  # renouvellement en instance
    a = ma()
    renewed = replace(a, events=(*a.events, ev(EventType.RENEWAL, date(2027, 9, 15))), expiry_date=None)
    assert verification_task(renewed, PA, date(2027, 9, 20)) is None
    withdrawn = replace(a, events=(*a.events, ev(EventType.WITHDRAWAL_BY_HOLDER, date(2027, 9, 15))))
    assert verification_task(withdrawn, PA, date(2027, 9, 20)) is None


def test_a_suspension_past_its_planned_end_without_lift_needs_checking() -> None:
    a = ma(expiry_date=date(2030, 1, 1))
    suspended = replace(a, events=(*a.events, ev(EventType.SUSPENSION, date(2027, 8, 10), end_date=date(2027, 9, 10))))
    assert verification_task(suspended, PA, date(2027, 9, 10)) is None
    task = verification_task(suspended, PA, date(2027, 9, 11))
    assert task is not None and task.reason is Reason.SUSPENSION_DUE
    lifted = replace(suspended, events=(*suspended.events, ev(EventType.SUSPENSION_LIFTED, date(2027, 9, 10))))
    assert verification_task(lifted, PA, date(2027, 9, 11)) is None
    open_ended = replace(a, events=(*a.events, ev(EventType.SUSPENSION, date(2027, 8, 10))))
    assert verification_task(open_ended, PA, date(2028, 1, 1)) is None


def test_reverification_is_due_after_181_days_and_lapses_after_366_ct_val_05() -> None:
    a = ma(expiry_date=date(2030, 1, 1), last_verified_at=date(2027, 1, 1))
    due = date(2027, 1, 1) + timedelta(days=180)
    assert verification_task(a, PA, due) is None
    task = verification_task(a, PA, due + timedelta(days=1))
    assert task is not None and task.reason is Reason.REVERIFICATION_DUE and task.since == due + timedelta(days=1)
    assert "niveau de preuve B" in task.message
    lapsed = verification_task(a, PA, date(2027, 1, 1) + timedelta(days=366))
    assert lapsed is not None and "vérification échue depuis le 2028-01-01, niveau de preuve D" in lapsed.message
    # Délai propre à la juridiction (paramètre) ; une revérification publiée clôt la tâche.
    assert verification_task(a, replace(PA, reverification_days=200), due + timedelta(days=1)) is None
    assert verification_task(replace(a, last_verified_at=due), PA, due + timedelta(days=1)) is None


def test_the_lifecycle_task_comes_first_and_a_withdrawn_authorisation_needs_none() -> None:
    old = ma(last_verified_at=date(2026, 1, 1))  # échue le 2027-09-07 et vérifiée il y a longtemps
    task = verification_task(old, PA, date(2027, 9, 8))
    assert task is not None and task.reason is Reason.EXPIRED
    withdrawn = replace(old, events=(*old.events, ev(EventType.WITHDRAWAL, date(2027, 1, 1))))
    assert verification_task(withdrawn, PA, date(2027, 9, 8)) is None
