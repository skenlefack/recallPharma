"""Lecture des fichiers importés : CSV (séparateur, encodage) et XLSX (chaînes, nombres, dates)."""

from __future__ import annotations

from datetime import date

import pytest

from recallpharma.curation.tabular import TableError, read_table
from tests.xlsx_fixture import make_xlsx


def test_csv_with_semicolons_and_excel_bom() -> None:
    content = "﻿juridiction;numero_amm;substances\r\nPA;PA-V-1;oxytétracycline 100 mg/mL\r\nPB;PB-V-2\r\n"
    headers, rows = read_table("liste.csv", content.encode("utf-8"))
    assert headers == ["juridiction", "numero_amm", "substances"]
    assert rows[0]["substances"] == "oxytétracycline 100 mg/mL"
    assert rows[1] == {"juridiction": "PB", "numero_amm": "PB-V-2", "substances": ""}  # cellule manquante


def test_csv_saved_by_excel_in_windows_encoding() -> None:
    headers, rows = read_table("liste.csv", "a,b\r\nflorfénicol,2\r\n".encode("cp1252"))
    assert headers == ["a", "b"] and rows[0]["a"] == "florfénicol"


def test_xlsx_strings_numbers_dates_and_gaps() -> None:
    content = make_xlsx(
        [
            ["numero_amm", "date_octroi", "page", "fabricant"],
            ["PA-V-1", date(2027, 3, 1), 4, None],
            [None, None, None, "Bêta"],
        ]
    )
    headers, rows = read_table("liste.xlsx", content)
    assert headers == ["numero_amm", "date_octroi", "page", "fabricant"]
    assert rows[0] == {"numero_amm": "PA-V-1", "date_octroi": "2027-03-01", "page": "4", "fabricant": ""}
    assert rows[1]["fabricant"] == "Bêta" and rows[1]["numero_amm"] == ""


def test_unreadable_workbook_is_refused() -> None:
    with pytest.raises(TableError):
        read_table("liste.xlsx", b"PK\x03\x04 pas une archive")
