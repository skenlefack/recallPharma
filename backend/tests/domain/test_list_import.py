"""Import d'une liste officielle : contrôle ligne par ligne (EXF-ING-06, CT-ING-06)."""

from __future__ import annotations

import pytest

from recallpharma.domain.list_import import (
    COLUMN_KEYS,
    ImportContext,
    ImportFormatError,
    check_rows,
    normalise_headers,
)
from recallpharma.domain.strength import parse_strength

CTX = ImportContext(
    jurisdictions=frozenset({"PA", "PB"}),
    substances={"oxytetracycline": "sub-01", "florfenicol": "sub-02", "flunixine": "sub-03"},
    registered=frozenset({("PA", "PAV20270001")}),
)


def row(**over: str) -> dict[str, str]:
    base = {
        "juridiction": "PA",
        "numero_amm": "PA-V-2027-0101",
        "denomination": "Produit-101",
        "forme_pharmaceutique": "solution injectable",
        "substances": "Oxytétracycline 100 mg/mL",
        "titulaire": "Laboratoires Alpha (fictif)",
        "date_octroi": "01/03/2027",
        "date_expiration": "",
        "voies": "IM | SC",
        "especes": "bovins, ovins",
        "fabricant": "",
        "condition_delivrance": "",
        "page": "3",
    }
    return {**base, **over}


def test_a_valid_row_becomes_a_proposal_payload_with_its_sources() -> None:
    result = check_rows([row()], CTX)
    assert result.errors == []
    [imported] = result.accepted
    p = imported.payload
    assert imported.line == 2 and imported.page == 3
    assert p["grant_date"] == "2027-03-01" and p["events"][0]["type"] == "octroi"
    assert p["product"]["routes"] == ["IM", "SC"] and p["product"]["target_species"] == ["bovins", "ovins"]
    assert p["product"]["components"] == [
        {
            "substance_id": "sub-01",
            "strength_as_stated": "100 mg/mL",
            "strength_value": "100",
            "strength_unit": "mg",
            "strength_basis": "par mL",
        }
    ]
    assert p["product"]["designation"] == "Oxytétracycline 100 mg/mL, solution injectable"
    assert "routes" in imported.sourced and "dispensing_condition" not in imported.sourced  # cellule vide
    assert p["spc"] is None  # posologie et délais restent à saisir


def test_each_error_names_its_line_and_column() -> None:
    rows = [
        row(),
        row(numero_amm="PA-V-2027-0102", juridiction="ZZ"),
        row(numero_amm="PA V 2027 0001"),  # déjà au registre (RG-01), écrit autrement
        row(numero_amm="PA-V-2027-0101"),  # doublon dans le fichier
        row(numero_amm="PA-V-2027-0105", substances="aspirine 10 mg/mL"),
        row(numero_amm="PA-V-2027-0106", date_octroi="31/02/2027"),
        row(numero_amm="PA-V-2027-0107", titulaire=""),
        row(numero_amm="PA-V-2027-0108", date_expiration="2026-01-01"),
        {k: "" for k in COLUMN_KEYS},  # ligne vide : ignorée
    ]
    result = check_rows(rows, CTX)
    assert len(result.accepted) == 1
    assert [(e.line, e.column) for e in result.errors] == [
        (3, "juridiction"),
        (4, "numero_amm"),
        (5, "numero_amm"),
        (6, "substances"),
        (7, "date_octroi"),
        (8, "titulaire"),
        (9, "date_expiration"),
    ]
    assert "RG-01" in result.errors[1].message and "en double" in result.errors[2].message
    assert "aspirine" in result.errors[3].message


def test_associations_and_ambiguous_percentages_are_kept_as_stated() -> None:
    [imported] = check_rows([row(substances="florfénicol 300 mg/mL + flunixine 16,5 mg/mL")], CTX).accepted
    assert [c["substance_id"] for c in imported.payload["product"]["components"]] == ["sub-02", "sub-03"]
    assert imported.payload["product"]["components"][1]["strength_value"] == "16.5"
    [ambiguous] = check_rows([row(substances="oxytétracycline 10 %")], CTX).accepted
    component = ambiguous.payload["product"]["components"][0]
    assert component["strength_as_stated"] == "10 %" and component["strength_value"] is None  # bloque (RG-07)


def test_headers_are_matched_loosely_and_required_columns_checked() -> None:
    headers = ["Juridiction", "Numéro AMM", "Dénomination", "Forme pharmaceutique", "Substances", "Titulaire"]
    with pytest.raises(ImportFormatError, match="date_octroi"):
        normalise_headers([], headers)
    rows = normalise_headers([{"Numéro AMM": " X-1 ", "Autre": "y"}], [*headers, "Date octroi", "Autre"])
    assert rows == [{"numero_amm": "X-1", "autre": "y"}]


def test_strengths_as_written_in_lists() -> None:
    assert parse_strength("500 000 UI/mL").value == 500000
    assert (parse_strength("2,5 g/kg").unit, parse_strength("2,5 g/kg").basis) == ("g", "par kg")
    assert parse_strength("10 % m/v").basis == "par mL"
    assert parse_strength("environ 5").is_ambiguous


def test_rows_outside_the_importer_scope_are_set_aside_ct_adm_01() -> None:
    scoped = ImportContext(CTX.jurisdictions, CTX.substances, CTX.registered, scope=frozenset({"PA"}))
    result = check_rows([row(), row(juridiction="PB", numero_amm="PB-V-2027-0101")], scoped)
    assert [r.line for r in result.accepted] == [2]
    assert [(e.line, e.column) for e in result.errors] == [(3, "juridiction")]
    assert "hors de votre périmètre" in result.errors[0].message
