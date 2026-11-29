"""Interdictions d'usage du RCP (RG-17) : alerte rouge pour l'espèce ou la catégorie de production demandée.

Une interdiction porte sur une espèce entière, sur une catégorie de production de l'espèce (vache laitière, poule
pondeuse) ou sur tous les animaux producteurs de denrées. Une interdiction portée par une catégorie ne s'étend pas à
l'espèce entière (D3, « Espèces ») : tant que la catégorie de l'animal n'est pas connue, elle est rappelée en orange,
sans conclure. La denrée demandée renseigne la catégorie : demander le lait d'une vache, c'est parler d'une femelle
en lactation.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from recallpharma.domain.banners import Banner, BannerLevel

PROHIBITION = "interdiction"
# Catégorie de l'animal hors de celles que le RCP interdit (choix « aucune de ces catégories »).
OTHER_CATEGORY = "autre"
# Espèces qui ne produisent pas de denrées : une interdiction « animaux producteurs de denrées » ne les vise pas.
_COMPANION_SPECIES = frozenset({"chiens", "chats"})
# Denrée demandée → mots qui désignent, dans le libellé d'une catégorie, les animaux qui la produisent.
_COMMODITY_MARKERS: dict[str, tuple[str, ...]] = {
    "lait": ("lait", "lactation", "traite"),
    "oeufs": ("oeuf", "pondeu", "ponte"),
    "miel": ("miel",),
}


@dataclass(frozen=True, slots=True)
class UseRestriction:
    species: str | None  # None : toutes les espèces productrices de denrées
    production_category: str | None  # None : l'espèce entière
    text: str  # libellé du RCP, affiché tel quel


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.replace("œ", "oe")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.lower()).split())


def restrictions_from(rows: Iterable[Mapping[str, Any]]) -> list[UseRestriction]:
    """Interdictions parmi les restrictions enregistrées au RCP (les autres restrictions ne sont pas des interdits)."""
    return [
        UseRestriction(r.get("species") or None, r.get("production_category") or None, str(r.get("text") or ""))
        for r in rows
        if r.get("type") == PROHIBITION
    ]


def _whole_food_chain(category: str) -> bool:
    return _fold(category).startswith("animaux producteurs")


def _implied_by_commodity(category: str, commodity: str | None) -> bool:
    markers = _COMMODITY_MARKERS.get(_fold(commodity or ""), ())
    folded = _fold(category)
    return any(m in folded for m in markers)


def categories_for(restrictions: Iterable[UseRestriction], species: str) -> list[str]:
    """Catégories de production interdites pour cette espèce, à proposer au choix sur la fiche."""
    out: list[str] = []
    for r in restrictions:
        category = r.production_category
        same_species = r.species is not None and _fold(r.species) == _fold(species)
        if category and same_species and not _whole_food_chain(category) and category not in out:
            out.append(category)
    return out


def check_use(
    restrictions: Iterable[UseRestriction],
    species: str,
    production_category: str | None = None,
    commodity: str | None = None,
) -> list[Banner]:
    """RG-17. `production_category` : None si la catégorie de l'animal n'est pas précisée ; `OTHER_CATEGORY` (ou
    toute valeur hors liste) si l'animal n'est dans aucune catégorie interdite. Rouge d'abord, sans doublon."""
    red: list[Banner] = []
    orange: list[Banner] = []
    for r in restrictions:
        if r.species is None:
            if _fold(species) in _COMPANION_SPECIES:
                continue
        elif _fold(r.species) != _fold(species):
            continue
        category = r.production_category
        if (
            not category
            or _whole_food_chain(category)
            or (production_category is not None and _fold(production_category) == _fold(category))
            or _implied_by_commodity(category, commodity)
        ):
            red.append(Banner("RG-17", BannerLevel.RED, f"Usage interdit par le RCP : {r.text}"))
        elif production_category is None:
            orange.append(
                Banner(
                    "RG-17",
                    BannerLevel.ORANGE,
                    f"Interdit chez les {category} : préciser la catégorie de production de l'animal. {r.text}",
                )
            )
    out: list[Banner] = []
    for b in red + orange:
        if b not in out:
            out.append(b)
    return out
