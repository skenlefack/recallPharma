"""Paramètres versionnés sous double contrôle (EXF-ADM-04, CT-ADM-04)."""

from __future__ import annotations

from datetime import date

import pytest

from recallpharma.domain import parameters as p
from recallpharma.domain.curation import Actor, ScopeError, WorkflowError
from recallpharma.domain.model import Jurisdiction

ADMIN = Actor("f1", frozenset({"Administrateur fonctionnel"}))
SECOND = Actor("f2", frozenset({"Administrateur fonctionnel"}))
TODAY = date(2027, 9, 7)


def test_only_approved_versions_whose_date_has_come_apply() -> None:
    changes = [
        p.Change("reverification_days", "PA", 90, date(2027, 9, 10), 0),
        p.Change("reverification_days", "PA", 120, date(2027, 9, 10), 1),  # même date : la plus récente l'emporte
        p.Change("banner.unverifiable", None, "Texte neuf pour le bandeau gris.", date(2027, 10, 1), 2),
    ]
    assert p.value_at(changes, "reverification_days", "PA", date(2027, 9, 9)) == 180
    assert p.value_at(changes, "reverification_days", "PA", date(2027, 9, 10)) == 120
    assert p.value_at(changes, "reverification_days", "PB", date(2027, 9, 10)) == 180
    eff = p.effective(changes, ["PA", "PB"], date(2027, 10, 1))
    assert eff.reverification_days == {"PA": 120}
    assert eff.texts.unverifiable == "Texte neuf pour le bandeau gris."
    assert eff.jurisdiction(Jurisdiction("PA", "Pays A", "pays", "UTC", 5)).reverification_days == 120
    assert p.effective([], ["PA"], TODAY) == p.DEFAULTS


def test_proposal_checks() -> None:
    assert p.check_proposal(ADMIN, "reverification_days", "PA", "90", TODAY, TODAY) == 90
    text = p.check_proposal(ADMIN, "banner.renewal_pending", None, "  Renouvellement   en cours. ", TODAY, TODAY)
    assert text == "Renouvellement en cours."
    tech = Actor("t", frozenset({"Administrateur technique"}))
    bad: list[tuple[Actor, str, str | None, object, date]] = [
        (tech, "reverification_days", "PA", 90, TODAY),
        (ADMIN, "inconnu", None, "x", TODAY),
        (ADMIN, "reverification_days", None, 90, TODAY),  # se règle par juridiction
        (ADMIN, "banner.unverifiable", "PA", "Un texte assez long.", TODAY),  # commun à toutes
        (ADMIN, "reverification_days", "PA", 10, TODAY),  # hors bornes
        (ADMIN, "reverification_days", "PA", True, TODAY),
        (ADMIN, "banner.unverifiable", None, "court", TODAY),
        (ADMIN, "reverification_days", "PA", 90, date(2027, 9, 6)),  # date d'effet passée
    ]
    for actor, key, juris, value, start in bad:
        with pytest.raises(WorkflowError):
            p.check_proposal(actor, key, juris, value, start, TODAY)
    scoped = Actor("f3", ADMIN.roles, frozenset({"PB"}))
    with pytest.raises(ScopeError):
        p.check_proposal(scoped, "reverification_days", "PA", 90, TODAY, TODAY)


def test_second_approver_is_another_functional_admin() -> None:
    pending = p.ChangeState.PENDING
    assert p.check_decision(SECOND, pending, "f1", None, True, None) is p.ChangeState.APPROVED
    assert p.check_decision(SECOND, pending, "f1", None, False, "texte ambigu") is p.ChangeState.REJECTED
    with pytest.raises(WorkflowError, match="second"):
        p.check_decision(ADMIN, pending, "f1", None, True, None)
    with pytest.raises(WorkflowError, match="motivé"):
        p.check_decision(SECOND, pending, "f1", None, False, " ")
    with pytest.raises(WorkflowError, match="déjà"):
        p.check_decision(SECOND, p.ChangeState.APPROVED, "f1", None, True, None)
