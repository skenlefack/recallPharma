"""RG-17 : interdictions d'usage du RCP pour l'espèce ou la catégorie de production demandée (CT-REG-03)."""

from __future__ import annotations

from recallpharma.domain.banners import BannerLevel
from recallpharma.domain.prohibitions import (
    OTHER_CATEGORY,
    UseRestriction,
    categories_for,
    check_use,
    restrictions_from,
)

DAIRY = UseRestriction(
    "bovins",
    "femelles dont le lait est destiné à la consommation",
    "Ne pas utiliser chez les femelles productrices de lait destiné à la consommation humaine.",
)
LAYERS = UseRestriction("poulets", "poules pondeuses", "Ne pas utiliser chez les oiseaux pondeurs d'œufs.")
FOOD_CHAIN = UseRestriction(
    None, "animaux producteurs de denrées", "Ne pas administrer aux animaux producteurs de denrées."
)
WHOLE_SPECIES = UseRestriction("ovins", None, "Ne pas utiliser chez les ovins.")


def levels(banners: list) -> list[BannerLevel]:
    return [b.level for b in banners]


def test_requested_category_gives_a_red_alert() -> None:
    banners = check_use([DAIRY], "bovins", "femelles dont le lait est destiné à la consommation")
    assert levels(banners) == [BannerLevel.RED]
    assert banners[0].rule == "RG-17" and DAIRY.text in banners[0].text


def test_a_category_prohibition_does_not_extend_to_the_whole_species() -> None:
    assert check_use([DAIRY], "bovins", OTHER_CATEGORY, "viande et abats") == []
    unknown = check_use([DAIRY], "bovins", None, "viande et abats")
    assert levels(unknown) == [BannerLevel.ORANGE]  # catégorie inconnue : rappel, sans conclure
    assert "préciser la catégorie de production" in unknown[0].text
    assert check_use([DAIRY], "porcins") == []


def test_the_commodity_implies_the_category() -> None:
    assert levels(check_use([DAIRY], "bovins", None, "lait")) == [BannerLevel.RED]
    assert levels(check_use([LAYERS], "poulets", None, "œufs")) == [BannerLevel.RED]
    assert levels(check_use([LAYERS], "poulets", OTHER_CATEGORY, "oeufs")) == [BannerLevel.RED]


def test_whole_species_and_food_producing_animals() -> None:
    assert levels(check_use([WHOLE_SPECIES], "ovins", OTHER_CATEGORY)) == [BannerLevel.RED]
    assert levels(check_use([FOOD_CHAIN], "porcins")) == [BannerLevel.RED]
    assert check_use([FOOD_CHAIN], "chiens") == []


def test_only_prohibitions_count_and_categories_are_offered_per_species() -> None:
    rows = [
        {"type": "interdiction", "species": "bovins", "production_category": DAIRY.production_category, "text": "x"},
        {"type": "précaution", "species": "bovins", "production_category": None, "text": "Manipuler avec des gants."},
        {"type": "interdiction", "species": None, "production_category": "animaux producteurs de denrées", "text": "x"},
    ]
    restrictions = restrictions_from(rows)
    assert len(restrictions) == 2
    assert categories_for(restrictions, "bovins") == [DAIRY.production_category]
    assert categories_for(restrictions, "porcins") == []
