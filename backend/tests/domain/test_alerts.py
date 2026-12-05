"""Publication des alertes sous double contrôle (EXF-ALR-01, CT-ALR-01)."""

from __future__ import annotations

import pytest

from recallpharma.domain import alerts as al
from recallpharma.domain.curation import Actor, WorkflowError

LEAD = Actor("lead", frozenset({"Responsable réglementaire"}))
LEAD2 = Actor("lead2", frozenset({"Responsable réglementaire"}))
VALIDATOR = Actor("b", frozenset({"Validateur"}))
FUNCTIONAL = Actor("adm", frozenset({"Administrateur fonctionnel"}))
TECH = Actor("tech", frozenset({"Administrateur technique", "Responsable réglementaire"}))
P = al.AlertState


def code(fn: object, *args: object) -> str:
    with pytest.raises(WorkflowError) as e:
        fn(*args)  # type: ignore[operator]
    return e.value.code


def test_only_the_regulatory_lead_proposes() -> None:
    assert al.check_alert_proposal(LEAD) is P.PENDING
    assert code(al.check_alert_proposal, VALIDATOR) == "forbidden"
    assert code(al.check_alert_proposal, FUNCTIONAL) == "forbidden"
    assert code(al.check_alert_proposal, TECH) == "tech_admin_cannot_validate"


def test_a_second_person_of_the_circuit_controls() -> None:
    assert al.check_alert_control(VALIDATOR, P.PENDING, "lead", True, None) is P.PUBLISHED
    assert al.check_alert_control(LEAD2, P.PENDING, "lead", False, "non recoupé") is P.REJECTED
    assert code(al.check_alert_control, LEAD, P.PENDING, "lead", True, None) == "same_person"
    assert code(al.check_alert_control, FUNCTIONAL, P.PENDING, "lead", True, None) == "forbidden"
    assert code(al.check_alert_control, VALIDATOR, P.PENDING, "lead", False, " ") == "reason_required"
    assert code(al.check_alert_control, VALIDATOR, P.PUBLISHED, "lead", True, None) == "invalid_state"


def test_closing_is_reserved_to_the_regulatory_lead() -> None:
    al.check_alert_closing(LEAD)
    assert code(al.check_alert_closing, VALIDATOR) == "forbidden"
