"""Référentiel : substances (CT-REF-01), présentations (CT-REF-03) et classement des antimicrobiens (CT-AMR-01)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.db

VALIDATOR, LEAD, TECH, VISITOR, FUNCTIONAL, AUDITOR = "cpt-06", "cpt-07", "cpt-10", "cpt-01", "cpt-09", "cpt-11"


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


DANOFLOXACINE: dict[str, Any] = {
    "inn_name": "danofloxacine",
    "synonyms": ["danofloxacin", "mésylate de danofloxacine"],
    "cas_number": "112398-08-0",
    "atcvet_code": "QJ01MA92",
    "is_antimicrobial": True,
    "antimicrobial_class": "fluoroquinolones",
    "who_category": "importance critique, priorité la plus élevée",
    "who_list_version": "2024",
    "woah_category": "AICV",
    "woah_list_version": "juin 2024",
}


def test_substance_created_found_by_synonym_ct_ref_01(client: TestClient) -> None:
    url = "/v1/curation/substances"
    assert client.post(url, headers=as_user(VISITOR), json=DANOFLOXACINE).status_code == 403
    assert client.post(url, headers=as_user(TECH), json=DANOFLOXACINE).status_code == 403  # RG-32

    # Code ATCvet inexistant : refusé, rien n'est créé.
    bad = client.post(url, headers=as_user(VALIDATOR), json={**DANOFLOXACINE, "atcvet_code": "QJ01MA99"})
    assert bad.status_code == 422 and "QJ01MA99" in bad.json()["title"]
    assert (
        client.post(url, headers=as_user(VALIDATOR), json={**DANOFLOXACINE, "cas_number": "112398-08-1"}).status_code
        == 422
    )

    r = client.post(url, headers=as_user(VALIDATOR), json=DANOFLOXACINE)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["id"] == "sub-21"
    assert (created["synonyms"], created["cas_number"], created["atcvet_code"]) == (
        ["danofloxacin", "mésylate de danofloxacine"],
        "112398-08-0",
        "QJ01MA92",
    )

    # Trouvée par un synonyme, sans accent ni casse.
    found = client.get("/v1/substances", params={"q": "MESYLATE DE DANO"}).json()
    assert [x["id"] for x in found] == ["sub-21"]
    assert [x["id"] for x in client.get("/v1/substances", params={"q": "112398-08-0"}).json()] == ["sub-21"]

    # Un nom ne désigne qu'une substance ; un numéro CAS non plus.
    clash = client.post(url, headers=as_user(VALIDATOR), json={"inn_name": "autre", "synonyms": ["Danofloxacin"]})
    assert clash.status_code == 409
    assert (
        client.post(
            url, headers=as_user(VALIDATOR), json={"inn_name": "autre", "cas_number": "112398-08-0"}
        ).status_code
        == 409
    )

    # Modification motivée, au journal avec l'état avant et après.
    put = f"{url}/sub-21"
    assert client.put(put, headers=as_user(LEAD), json=DANOFLOXACINE).status_code == 422  # motif obligatoire
    updated = client.put(
        put, headers=as_user(LEAD), json={**DANOFLOXACINE, "synonyms": ["danofloxacin"], "reason": "synonyme retiré"}
    )
    assert updated.status_code == 200 and updated.json()["synonyms"] == ["danofloxacin"]
    audit = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_id": "sub-21"}).json()["events"]
    assert [(e["action"], e["actor"]) for e in reversed(audit)] == [
        ("substance.created", VALIDATOR),
        ("substance.updated", LEAD),
    ]
    assert audit[0]["before"]["synonyms"] == ["danofloxacin", "mésylate de danofloxacine"]


def test_synonym_finds_authorisations(client: TestClient) -> None:
    hits = client.get("/v1/search", params={"q": "polymyxine E"}).json()["hits"]
    assert hits and all("colistine" in h["substances"] for h in hits)


def test_inn_of_a_used_substance_is_kept(client: TestClient) -> None:
    body = client.get("/v1/substances/sub-07").json()
    keep = {k: body[k] for k in DANOFLOXACINE}
    renamed = client.put(
        "/v1/curation/substances/sub-07",
        headers=as_user(VALIDATOR),
        json={**keep, "inn_name": "colistin", "reason": "essai"},
    )
    assert renamed.status_code == 409  # les listes de substances interdites citent la dénomination (RG-19)


def test_colistine_sheet_ct_amr_01(client: TestClient) -> None:
    sheet = client.get("/v1/substances/sub-07").json()
    assert sheet["inn_name"] == "colistine"
    assert (sheet["atcvet_code"], sheet["atcvet_label"]) == ("QJ01XB01", "colistine")
    assert [lvl["code"] for lvl in sheet["atcvet_levels"]] == ["QJ", "QJ01", "QJ01X", "QJ01XB"]
    assert sheet["atcvet_levels"][-1]["label"] == "Polymyxines"
    assert (sheet["who_category"], sheet["who_list_version"]) == (
        "importance critique, priorité la plus élevée",
        "2024",
    )
    assert (sheet["woah_category"], sheet["woah_list_version"]) == ("ATIV", "juin 2024")
    assert sheet["woah_label"] == "agent antimicrobien très important en médecine vétérinaire"
    assert sheet["antimicrobial_class"] == "polymyxines"
    assert [b["rule"] for b in sheet["banners"]] == ["RG-20"]
    assert sheet["authorisations"] > 0
    assert client.get("/v1/substances/sub-13").json()["banners"] == []  # ivermectine : pas un antimicrobien
    assert client.get("/v1/substances/sub-99").status_code == 404


def test_presentations_listed_with_quantity_ct_ref_03(client: TestClient) -> None:
    url = "/v1/curation/products/prd-007/presentations"  # ivermectine 10 mg/mL
    assert (
        client.post(
            url, headers=as_user(TECH), json={"container": "flacon", "pack_size_value": 500, "pack_size_unit": "mL"}
        ).status_code
        == 403
    )
    for value, unit in ((250, "mL"), (1, "L")):
        r = client.post(
            url,
            headers=as_user(VALIDATOR),
            json={"container": "flacon", "pack_size_value": value, "pack_size_unit": unit},
        )
        assert r.status_code == 201, r.text
    dup = client.post(
        url, headers=as_user(VALIDATOR), json={"container": "flacon", "pack_size_value": 250, "pack_size_unit": "mL"}
    )
    assert dup.status_code == 409
    tablets = client.post(
        url,
        headers=as_user(VALIDATOR),
        json={"container": "boîte", "pack_size_value": 10, "pack_size_unit": "comprimés"},
    )
    assert tablets.status_code == 422  # aucune teneur « par comprimé »

    sheet = client.get("/v1/authorisations/amm-007").json()
    shown = {
        (p["container"], p["pack_size_value"], p["pack_size_unit"]): p["quantities"] for p in sheet["presentations"]
    }
    assert shown[("flacon", "250", "mL")] == [
        {"substance": "ivermectine", "as_labelled": "2500", "unit": "mg", "notice": None}
    ]
    assert shown[("flacon", "1", "L")][0]["as_labelled"] == "10000"  # 1 L = 1 000 mL × 10 mg/mL
    assert any(c["substance_id"] == "sub-13" and c["atcvet_code"] == "QP54AA01" for c in sheet["components"])

    rows = {p["id"]: p for p in client.get("/v1/curation/products", headers=as_user(VALIDATOR)).json()}
    assert len(rows["prd-007"]["presentations"]) == len(sheet["presentations"])
    assert client.get("/v1/curation/products", headers=as_user(VISITOR)).status_code == 403


def test_seeded_presentations(client: TestClient) -> None:
    combined = client.get("/v1/authorisations/amm-012").json()["presentations"]  # amoxicilline + colistine, 1 kg
    assert combined[0]["quantities"] == [
        {"substance": "amoxicilline", "as_labelled": "100000", "unit": "mg", "notice": None},
        {"substance": "colistine", "as_labelled": "250000000", "unit": "UI", "notice": None},
    ]
    tablets = client.get("/v1/authorisations/amm-013").json()["presentations"]
    assert tablets[0]["quantities"][0]["as_labelled"] == "500"  # 10 comprimés de 50 mg
    two = client.get("/v1/authorisations/amm-001").json()["presentations"]  # deux flacons du même produit
    assert [(p["pack_size_value"], p["quantities"][0]["as_labelled"]) for p in two] == [
        ("50", "5000"),
        ("100", "10000"),
    ]


def test_ambiguous_strength_explained(client: TestClient) -> None:
    sheet = client.get("/v1/curation/products", headers=as_user(VALIDATOR)).json()
    albendazole = next(p for p in sheet if p["id"] == "prd-024")
    assert (
        albendazole["presentations"][0]["quantities"][0]["notice"] == "Teneur ambiguë : quantité non calculable (RG-07)"
    )


def test_scoped_validator(client: TestClient) -> None:
    def scope(codes: list[str]) -> None:
        client.put(
            f"/v1/admin/accounts/{VALIDATOR}/jurisdictions",
            headers=as_user(FUNCTIONAL),
            json={"jurisdictions": codes, "reason": "essai du périmètre"},
        )

    scope(["PA"])
    try:
        assert (
            client.post("/v1/curation/substances", headers=as_user(VALIDATOR), json={"inn_name": "essai"}).status_code
            == 403
        )
        both = "/v1/curation/products/prd-001/presentations"  # AMM au Pays A et au Pays B
        body = {"container": "flacon", "pack_size_value": 20, "pack_size_unit": "mL"}
        assert client.post(both, headers=as_user(VALIDATOR), json=body).status_code == 403
        only_a = "/v1/curation/products/prd-005/presentations"  # AMM au seul Pays A
        assert client.post(only_a, headers=as_user(VALIDATOR), json={**body, "pack_size_unit": "g"}).status_code == 201
    finally:
        scope([])
