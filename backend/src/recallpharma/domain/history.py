"""Historique bitemporel des attributs d'une AMM (EXF-REF-07, CT-REF-07).

Chaque publication ajoute une version : ses valeurs, la date à partir de laquelle elles valent (`valid_from`, temps
réglementaire) et l'instant où RecallPharma les a enregistrées (`recorded_at`, temps de connaissance). La fiche
demandée au `as_of` d'une date passée restitue la version alors en vigueur ; avec `known_at`, telle que le registre
la connaissait ce jour-là. Rien n'est jamais écrasé : une correction est une version de plus.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

# Attributs versionnés, avec leur libellé. Le produit (nom, forme, composition) et le RCP ont leurs propres versions.
FIELDS: dict[str, str] = {
    "ma_number": "Numéro d'AMM",
    "procedure": "Procédure",
    "holder": "Titulaire",
    "manufacturer": "Fabricant",
    "dispensing_condition": "Conditions de délivrance",
    "grant_date": "Date d'octroi",
    "expiry_date": "Échéance",
    "renewal_pending": "Renouvellement en instance",
}


class Dated(Protocol):
    """Ce qui a une date d'effet et un instant d'enregistrement : version d'attributs, version de RCP."""

    @property
    def valid_from(self) -> date: ...

    @property
    def recorded_at(self) -> datetime: ...


@dataclass(frozen=True)
class Version:
    valid_from: date
    recorded_at: datetime
    values: Mapping[str, Any]
    proposal_id: int | None = None


@dataclass(frozen=True)
class Change:
    field: str
    label: str
    before: Any
    after: Any
    valid_from: date
    recorded_at: datetime
    proposal_id: int | None


def known[D: Dated](versions: Iterable[D], known_at: date | None) -> list[D]:
    """Versions enregistrées au plus tard le jour `known_at` (toutes si None), dans l'ordre réglementaire."""
    kept = [v for v in versions if known_at is None or v.recorded_at.date() <= known_at]
    return sorted(kept, key=lambda v: (v.valid_from, v.recorded_at))


def version_at[D: Dated](versions: Sequence[D], as_of: date, known_at: date | None = None) -> D | None:
    """Version en vigueur le jour `as_of`, telle que connue le jour `known_at`.

    Deux versions valant à partir du même jour : la plus récemment enregistrée l'emporte (correction). Avant la
    première date de validité, la première version connue s'applique : il n'existe pas de valeur plus ancienne.
    """
    candidates = known(versions, known_at)
    if not candidates:
        return None
    in_force = [v for v in candidates if v.valid_from <= as_of]
    return in_force[-1] if in_force else candidates[0]


def changes(versions: Sequence[Version], known_at: date | None = None) -> list[Change]:
    """Changements successifs des attributs, champ par champ, avec la valeur avant et après (historique de la fiche)."""
    out: list[Change] = []
    previous: Mapping[str, Any] | None = None
    for v in known(versions, known_at):
        if previous is not None:
            for field, label in FIELDS.items():
                if previous.get(field) != v.values.get(field):
                    out.append(
                        Change(
                            field,
                            label,
                            previous.get(field),
                            v.values.get(field),
                            v.valid_from,
                            v.recorded_at,
                            v.proposal_id,
                        )
                    )
        previous = v.values
    return out
