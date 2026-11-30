"""Filtres de la recherche (EXF-RCH-02, CT-RCH-02) : espèce, famille de forme pharmaceutique, statut calculé.

La forme se filtre par famille (« injectable » couvre solution et suspension injectables), le statut sur la
valeur calculée à la date demandée (RG-03), jamais sur une valeur saisie.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from recallpharma.domain.list_import import fold
from recallpharma.domain.model import Status


@dataclass(frozen=True, slots=True)
class FormFamily:
    code: str
    label: str
    marker: str  # fragment recherché dans la forme repliée (sans casse ni accents)


FORM_FAMILIES: tuple[FormFamily, ...] = (
    FormFamily("injectable", "Injectables", "injectable"),
    FormFamily("buvable", "Buvables", "buvable"),
    FormFamily("comprime", "Comprimés", "comprime"),
    FormFamily("premelange", "Prémélanges médicamenteux", "premelange"),
    FormFamily("pour-on", "Pour-on", "pour on"),
)
FAMILY_BY_CODE = {f.code: f for f in FORM_FAMILIES}
STATUSES = (Status.VALID.value, *(s.value for s in Status if s is not Status.VALID))  # « valide » en tête


def family_of(pharmaceutical_form: str) -> FormFamily | None:
    folded = fold(pharmaceutical_form)
    return next((f for f in FORM_FAMILIES if f.marker in folded), None)


def families_present(forms: Iterable[str]) -> list[FormFamily]:
    """Familles représentées dans le registre, dans l'ordre de la liste : le filtre ne propose que celles-là."""
    codes = {f.code for form in forms if (f := family_of(form))}
    return [f for f in FORM_FAMILIES if f.code in codes]
