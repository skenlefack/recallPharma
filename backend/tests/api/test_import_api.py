"""Import d'une liste officielle par l'API (EXF-ING-06, CT-ING-06) : 20 lignes dont 3 erronées."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.xlsx_fixture import make_xlsx

pytestmark = pytest.mark.db

A, TECH = "cpt-06", "cpt-10"
HEADERS = ["juridiction", "numero_amm", "denomination", "forme_pharmaceutique", "substances", "titulaire",
           "date_octroi", "voies", "especes", "page"]  # fmt: skip


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


def deposit(client: TestClient) -> int:
    res = client.post(
        "/v1/curation/documents",
        headers=as_user(A),
        files={"file": ("liste-pa.pdf", b"%PDF-1.4 liste officielle (SPECIMEN)", "application/pdf")},
        data={"title": "Liste des AMM, Pays A (SPÉCIMEN)", "nature": "officielle", "document_date": "2027-08-20"},
    )
    assert res.status_code == 201, res.text
    return int(res.json()["id"])


def lines() -> list[list[str]]:
    rows = [
        ["PA", f"PA-V-2027-02{i:02d}", f"Produit-2{i:02d}", "solution injectable", "oxytétracycline 100 mg/mL",
         "Laboratoires Alpha (fictif)", "2027-03-01", "IM", "bovins", str(1 + i // 10)]
        for i in range(20)
    ]  # fmt: skip
    rows[4][4] = "aspirine 10 mg/mL"  # ligne 6 : substance inconnue
    rows[9][1] = "PA-V-2023-0001"  # ligne 11 : numéro déjà au registre (RG-01)
    rows[15][6] = "2027-13-40"  # ligne 17 : date illisible
    return rows


def csv_bytes(rows: list[list[str]]) -> bytes:
    return ("﻿" + "\r\n".join(";".join(r) for r in [HEADERS, *rows]) + "\r\n").encode("utf-8")


def post(client: TestClient, document_id: int, name: str, content: bytes, user: str = A) -> Any:
    return client.post(
        "/v1/curation/imports",
        headers=as_user(user),
        files={"file": (name, content, "text/csv")},
        data={"document_id": str(document_id)},
    )


def test_twenty_rows_three_errors_ct_ing_06(client: TestClient) -> None:
    doc = deposit(client)
    before = client.get("/v1/search", params={"q": "Produit-2"}).json()["hits"]
    res = post(client, doc, "liste.csv", csv_bytes(lines()))
    assert res.status_code == 201, res.text
    report = res.json()
    assert report["rows"] == 20 and len(report["created"]) == 17
    assert [(e["line"], e["column"]) for e in report["errors"]] == [
        (6, "substances"),
        (11, "numero_amm"),
        (17, "date_octroi"),
    ]
    first = report["created"][0]
    proposal = client.get(f"/v1/curation/proposals/{first['proposal_id']}", headers=as_user(A)).json()
    assert proposal["state"] == "proposée" and proposal["origin"] == "import"
    assert proposal["provenance"]["ma_number"] == {"document_id": doc, "page": 1, "zone": "ligne 2"}
    # La liste ne donne ni posologie ni délais : à compléter avant soumission.
    assert {i["field"] for i in proposal["issues"]} >= {"posology", "withdrawal_periods"}
    assert first["issues"] == len(proposal["issues"])
    # Rien n'est publié.
    assert client.get("/v1/search", params={"q": "Produit-2"}).json()["hits"] == before

    # Réimporter le même fichier : les 17 numéros sont désormais en cours de validation.
    again = post(client, doc, "liste.csv", csv_bytes(lines())).json()
    assert again["created"] == [] and len(again["errors"]) == 20


def test_xlsx_template_and_refusals(client: TestClient) -> None:
    doc = client.get("/v1/curation/documents", headers=as_user(A)).json()[0]["id"]  # déposé au test précédent
    workbook = make_xlsx(
        [
            HEADERS,
            [
                "PA",
                "PA-V-2027-0300",
                "Produit-300",
                "comprimé",
                "albendazole 250 mg/comprimé",
                "Laboratoires Alpha (fictif)",
                date(2027, 4, 2),
                "orale",
                "ovins | caprins",
                2,
            ],
        ]
    )
    report = post(client, doc, "liste.xlsx", workbook).json()
    [created] = report["created"]
    proposal = client.get(f"/v1/curation/proposals/{created['proposal_id']}", headers=as_user(A)).json()
    assert proposal["payload"]["grant_date"] == "2027-04-02"
    assert proposal["payload"]["product"]["target_species"] == ["ovins", "caprins"]
    assert proposal["provenance"]["components"]["page"] == 2

    template = client.get("/v1/curation/imports/template", headers=as_user(A))
    assert template.headers["content-type"].startswith("text/csv")
    assert template.content.decode("utf-8-sig").splitlines()[0].startswith("juridiction;numero_amm;")

    missing = post(client, doc, "liste.csv", b"juridiction;numero_amm\r\nPA;X\r\n")
    assert missing.status_code == 422 and "date_octroi" in missing.json()["title"]
    unknown_doc = post(client, 999999, "liste.csv", csv_bytes(lines()[:1]))
    assert unknown_doc.status_code == 404
    assert post(client, doc, "liste.csv", csv_bytes(lines()[:1]), user=TECH).status_code == 403  # RG-32
