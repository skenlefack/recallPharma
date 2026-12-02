"""Historique bitemporel des attributs d'une AMM (EXF-REF-07, CT-REF-07)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from recallpharma.domain.history import Version, changes, version_at


def at(day: str, hour: int = 9) -> datetime:
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), UTC).replace(hour=hour)


ALPHA = {"holder": "Alpha", "manufacturer": "Beta", "expiry_date": None}
GAMMA = {**ALPHA, "holder": "Gamma"}
GAMMA_CORRECTED = {**GAMMA, "holder": "Gamma SA"}

HISTORY = [
    Version(date(2020, 1, 1), at("2020-01-02"), ALPHA, 1),
    # Transfert effectif au 1er septembre 2027, enregistré le 7.
    Version(date(2027, 9, 1), at("2027-09-07"), GAMMA, 2),
    # Correction du nom le 10, pour la même date d'effet : elle l'emporte, sans effacer la précédente.
    Version(date(2027, 9, 1), at("2027-09-10"), GAMMA_CORRECTED, 3),
]


def holder(as_of: str, known_at: str | None = None) -> str:
    v = version_at(HISTORY, date.fromisoformat(as_of), date.fromisoformat(known_at) if known_at else None)
    assert v is not None
    return str(v.values["holder"])


def test_the_value_in_force_at_the_requested_date_is_returned() -> None:
    assert holder("2027-08-31") == "Alpha"
    assert holder("2027-09-01") == "Gamma SA"
    assert holder("2019-06-01") == "Alpha"  # avant toute date de validité : la première version


def test_what_the_registry_knew_on_a_given_day() -> None:
    assert holder("2027-09-05", known_at="2027-09-06") == "Alpha"  # le transfert n'était pas encore enregistré
    assert holder("2027-09-05", known_at="2027-09-08") == "Gamma"  # connu, pas encore corrigé
    assert holder("2027-09-05", known_at="2027-09-10") == "Gamma SA"
    assert version_at(HISTORY, date(2027, 9, 5), date(2019, 1, 1)) is None


def test_history_lists_each_change_with_before_and_after() -> None:
    listed = [(c.field, c.before, c.after, c.valid_from, c.proposal_id) for c in changes(HISTORY)]
    assert listed == [
        ("holder", "Alpha", "Gamma", date(2027, 9, 1), 2),
        ("holder", "Gamma", "Gamma SA", date(2027, 9, 1), 3),
    ]
    assert [c.after for c in changes(HISTORY, known_at=date(2027, 9, 8))] == ["Gamma"]
    assert changes(HISTORY[:1]) == []
