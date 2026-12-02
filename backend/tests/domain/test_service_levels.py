"""Âges des objectifs de service du D11, en jours ouvrés."""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st

from recallpharma.domain.service_levels import business_days_between

MONDAY = date(2027, 9, 6)


def test_weekends_are_not_counted() -> None:
    assert business_days_between(MONDAY, MONDAY) == 0
    assert business_days_between(MONDAY, MONDAY + timedelta(days=4)) == 4  # vendredi
    assert business_days_between(MONDAY + timedelta(days=4), MONDAY + timedelta(days=7)) == 1  # vendredi → lundi
    assert business_days_between(MONDAY + timedelta(days=5), MONDAY + timedelta(days=6)) == 0  # samedi → dimanche
    assert business_days_between(MONDAY, MONDAY + timedelta(days=14)) == 10
    assert business_days_between(MONDAY, MONDAY - timedelta(days=3)) == 0


@given(st.dates(date(2020, 1, 1), date(2035, 1, 1)), st.integers(0, 400))
def test_matches_a_day_by_day_count(start: date, span: int) -> None:
    end = start + timedelta(days=span)
    expected = sum(1 for i in range(1, span + 1) if (start + timedelta(days=i)).weekday() < 5)
    assert business_days_between(start, end) == expected
