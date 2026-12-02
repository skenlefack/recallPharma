"""Objectifs de service du D11 mesurés par l'application (ENF-OBS-01) : âges comptés en jours ouvrés."""

from __future__ import annotations

from datetime import date, timedelta


def business_days_between(start: date, end: date) -> int:
    """Jours ouvrés (lundi à vendredi) écoulés de `start` à `end` ; 0 si `end` précède `start`.

    Les jours fériés ne sont pas retirés : le calendrier diffère d'une juridiction à l'autre, et l'alerte
    compte alors au plus un jour de trop, ce qui la rend plus prudente.
    """
    if end <= start:
        return 0
    weeks, rest = divmod((end - start).days, 7)
    days = weeks * 5
    for i in range(1, rest + 1):
        if (start + timedelta(days=i)).weekday() < 5:
            days += 1
    return days
