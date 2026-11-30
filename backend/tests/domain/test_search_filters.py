"""Familles de forme pour le filtre de recherche (CT-RCH-02)."""

from __future__ import annotations

from recallpharma.domain.search_filters import families_present, family_of


def test_forms_fall_into_families() -> None:
    assert family_of("Solution injectable").code == "injectable"  # type: ignore[union-attr]
    assert family_of("suspension injectable").code == "injectable"  # type: ignore[union-attr]
    assert family_of("poudre pour solution buvable").code == "buvable"  # type: ignore[union-attr]
    assert family_of("Comprimé sécable").code == "comprime"  # type: ignore[union-attr]
    assert family_of("Prémélange médicamenteux").code == "premelange"  # type: ignore[union-attr]
    assert family_of("Pour-on").code == "pour-on"  # type: ignore[union-attr]
    assert family_of("bolus intraruminal") is None


def test_only_present_families_are_offered_in_list_order() -> None:
    present = families_present(["comprimé", "solution injectable", "suspension injectable"])
    assert [f.code for f in present] == ["injectable", "comprime"]
