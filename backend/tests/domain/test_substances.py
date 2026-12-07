"""Substances (EXF-REF-01) et classement des antimicrobiens (EXF-AMR-01) : contrôles de saisie."""

from __future__ import annotations

from decimal import Decimal

import pytest

from recallpharma.domain.curation import Actor, Role, WorkflowError
from recallpharma.domain.strength import Strength, active_quantity, content_in
from recallpharma.domain.substances import (
    SubstanceEntry,
    SubstanceError,
    atcvet_ancestors,
    cas_is_valid,
    check_reference_editor,
    check_substance,
    name_clash,
)

INDEX = {"QJ01MA92", "QJ01XB01"}


def known(code: str) -> bool:
    return code in INDEX


def test_cas_check_digit() -> None:
    assert cas_is_valid("1066-17-7")  # colistine
    assert cas_is_valid("79-57-2")  # oxytétracycline
    assert not cas_is_valid("1066-17-8")  # clé fausse
    assert not cas_is_valid("106617-7")


def test_atcvet_levels() -> None:
    assert atcvet_ancestors("QJ01XB01") == ["QJ", "QJ01", "QJ01X", "QJ01XB"]


def test_substance_normalised_ct_ref_01() -> None:
    entry = check_substance(
        SubstanceEntry(
            inn_name="  danofloxacine ",
            synonyms=("danofloxacin", "Danofloxacine", "  mésylate de danofloxacine ", "DANOFLOXACIN", ""),
            cas_number="112398-08-0",
            atcvet_code="qj01ma92",
            is_antimicrobial=True,
            antimicrobial_class="fluoroquinolones",
            who_category="importance critique, priorité la plus élevée",
            who_list_version="2024",
            woah_category="AICV",
            woah_list_version="juin 2024",
        ),
        known,
    )
    assert entry.inn_name == "danofloxacine"
    assert entry.synonyms == ("danofloxacin", "mésylate de danofloxacine")  # doublons et dénomination retirés
    assert entry.atcvet_code == "QJ01MA92"


@pytest.mark.parametrize(
    ("entry", "field"),
    [
        (SubstanceEntry("x"), "inn_name"),
        (SubstanceEntry("danofloxacine", cas_number="112398-08-1"), "cas_number"),
        (SubstanceEntry("danofloxacine", atcvet_code="QJ01MA99"), "atcvet_code"),  # absent de l'index
        (SubstanceEntry("danofloxacine", atcvet_code="QJ01"), "atcvet_code"),  # pas un code de substance
        (
            SubstanceEntry("danofloxacine", who_category="importance critique", who_list_version="2024"),
            "is_antimicrobial",
        ),
        (
            SubstanceEntry("danofloxacine", is_antimicrobial=True, who_category="importance critique"),
            "who_list_version",
        ),
        (SubstanceEntry("danofloxacine", is_antimicrobial=True, woah_category="AICV"), "woah_list_version"),
        (SubstanceEntry("danofloxacine", is_antimicrobial=True, woah_category="ZZZ"), "woah_category"),
        (
            SubstanceEntry("danofloxacine", is_antimicrobial=True, who_category="vitale", who_list_version="2024"),
            "who_category",
        ),
    ],
)
def test_invalid_substance_refused(entry: SubstanceEntry, field: str) -> None:
    with pytest.raises(SubstanceError) as e:
        check_substance(entry, known)
    assert e.value.field == field


def test_a_name_designates_one_substance() -> None:
    entry = SubstanceEntry("polymyxine b", synonyms=("Polymyxine E",))
    assert name_clash(entry, [("colistine", ["polymyxine E", "colistin"])]) == "Polymyxine E"
    assert name_clash(entry, [("colistine", ["colistin"])]) is None


def test_reference_editors() -> None:
    check_reference_editor(Actor("v", frozenset({Role.VALIDATOR.value})), shared=True)
    for roles in ({Role.TECH_ADMIN.value}, {"Visiteur"}):
        with pytest.raises(WorkflowError):
            check_reference_editor(Actor("x", frozenset(roles)))
    scoped = Actor("v", frozenset({Role.VALIDATOR.value}), frozenset({"PA"}))
    check_reference_editor(scoped)  # présentation : le périmètre se contrôle sur les AMM du produit
    with pytest.raises(WorkflowError):
        check_reference_editor(scoped, shared=True)


def test_presentation_quantity_rg_31() -> None:
    per_ml = Strength("100 mg/mL", Decimal(100), "mg", "par mL")
    assert active_quantity(per_ml, Decimal(100), "mL").as_labelled == Decimal(10000)
    assert active_quantity(per_ml, Decimal(1), "L").as_labelled == Decimal(100000)  # 1 L = 1 000 mL
    per_tablet = Strength("50 mg par comprimé", Decimal(50), "mg", "par comprimé")
    assert active_quantity(per_tablet, Decimal(10), "comprimés").as_labelled == Decimal(500)
    assert content_in(Decimal(25), "kg", "g") == Decimal(25000)
    with pytest.raises(ValueError):
        active_quantity(per_ml, Decimal(10), "comprimés")
