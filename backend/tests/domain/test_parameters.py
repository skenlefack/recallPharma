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


def test_validity_and_banned_list_are_versioned_per_jurisdiction_ct_reg_06() -> None:
    base = Jurisdiction("PA", "Pays A", "pays", "UTC", 5)
    changes = [
        p.Change("validity_years", "PA", 10, date(2027, 9, 15), 0),
        p.Change("validity_years", "PB", 0, date(2027, 9, 15), 1),  # 0 : durée illimitée
        p.Change("banned_substances", "PA", ["colistine"], date(2027, 9, 15), 2),
    ]
    before = p.effective(changes, ["PA", "PB"], date(2027, 9, 14)).jurisdiction(base)
    assert (before.validity_years, before.banned_substances, before.banned_list_communicated) == (5, frozenset(), False)
    eff = p.effective(changes, ["PA", "PB"], date(2027, 9, 15))
    after = eff.jurisdiction(base)
    assert (after.validity_years, after.banned_substances, after.banned_list_communicated) == (
        10,
        frozenset({"colistine"}),
        True,
    )
    assert eff.jurisdiction(Jurisdiction("PB", "Pays B", "pays", "UTC", 5)).validity_years is None
    known = {"colistine", "florfénicol"}
    assert p.check_proposal(ADMIN, "validity_years", "PA", "10", TODAY, TODAY) == 10
    assert p.check_proposal(ADMIN, "banned_substances", "PA", [" colistine", "colistine"], TODAY, TODAY, known) == [
        "colistine"
    ]
    for key, value in (("validity_years", 51), ("banned_substances", ["inconnue"]), ("banned_substances", "colistine")):
        with pytest.raises(WorkflowError):
            p.check_proposal(ADMIN, key, "PA", value, TODAY, TODAY, known)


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
