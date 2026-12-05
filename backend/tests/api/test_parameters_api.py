"""CT-ADM-04 : texte d'un bandeau et délai de revérification modifiés sans livraison de code, appliqués à leur
date d'effet après double approbation."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.db

FUNCTIONAL, SECOND, TECH, AUDITOR = "cpt-09", "cpt-14", "cpt-10", "cpt-11"
NEW_TEXT = "Ne pas délivrer ; rapporter les stocks au grossiste selon la décision de l'autorité (texte de test)."


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


def propose(client: TestClient, user: str = FUNCTIONAL, **body: Any) -> Any:
    return client.post("/v1/admin/parameters/changes", headers=as_user(user), json={"reason": "CT-ADM-04", **body})


def decide(client: TestClient, change_id: int, user: str = SECOND, **body: Any) -> Any:
    return client.post(f"/v1/admin/parameters/changes/{change_id}/decision", headers=as_user(user), json=body)


def parameter(client: TestClient, key: str, as_of: str) -> dict[str, Any]:
    params = client.get("/v1/admin/parameters", headers=as_user(AUDITOR), params={"as_of": as_of}).json()
    return next(p for p in params["parameters"] if p["key"] == key)


def red_text(client: TestClient, as_of: str) -> str:
    sheet = client.get("/v1/authorisations/amm-002", params={"as_of": as_of}).json()
    return str(next(b["text"] for b in sheet["assessment"]["banners"] if b["rule"] == "RG-15"))


def test_banner_text_changes_at_its_effective_date_after_second_approval(client: TestClient) -> None:
    body = {"key": "banner.do_not_dispense", "value": NEW_TEXT, "effective_from": "2027-09-10"}
    assert propose(client, TECH, **body).status_code == 403
    r = propose(client, **body)
    assert r.status_code == 201, r.text
    change = r.json()
    assert change["state"] == "en attente d'approbation"
    assert NEW_TEXT not in red_text(client, "2027-09-12")  # sans approbation, aucun effet

    assert decide(client, change["id"], FUNCTIONAL, approve=True).status_code == 403  # pas d'auto-approbation
    assert decide(client, change["id"], approve=False).status_code == 422  # rejet non motivé
    approved = decide(client, change["id"], approve=True).json()
    assert approved["state"] == "approuvé" and approved["decided_by"] == SECOND
    assert decide(client, change["id"], approve=True).status_code == 409

    assert NEW_TEXT not in red_text(client, "2027-09-09")
    assert NEW_TEXT in red_text(client, "2027-09-10")
    hits = client.get("/v1/search", params={"q": "Produit-002", "as_of": "2027-09-10"}).json()["hits"]
    assert any(NEW_TEXT in b["text"] for h in hits for b in h["assessment"]["banners"])

    banner = parameter(client, "banner.do_not_dispense", "2027-09-10")
    assert banner["values"] == [{"jurisdiction": None, "value": NEW_TEXT, "is_default": False}]
    events = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_type": "parameter"}).json()
    assert [e["action"] for e in events["events"]][:2] == ["parameter.approved", "parameter.proposed"]
    assert events["events"][0]["before"]["value"] != NEW_TEXT


def test_reverification_delay_per_jurisdiction(client: TestClient) -> None:
    rows = client.get(
        "/v1/admin/authorisations", headers=as_user(AUDITOR), params={"jurisdiction": "PA", "state": "publiée"}
    ).json()
    day = date(2027, 9, 20)
    target = next(r for r in rows if 100 < (day - date.fromisoformat(r["last_verified_at"])).days < 170)

    def due(as_of: date) -> bool:
        sheet = client.get(f"/v1/authorisations/{target['id']}", params={"as_of": as_of.isoformat()}).json()
        return "à revérifier" in sheet["assessment"]["mentions"]

    assert not due(day)
    assert propose(client, key="reverification_days", value=90, effective_from="2027-09-15").status_code == 422
    r = propose(client, key="reverification_days", jurisdiction="PA", value=90, effective_from="2027-09-15")
    rejected = decide(client, r.json()["id"], approve=False, reason="Délai à discuter avec l'autorité").json()
    assert rejected["state"] == "rejeté"
    assert not due(day)

    r = propose(client, key="reverification_days", jurisdiction="PA", value=90, effective_from="2027-09-15")
    assert decide(client, r.json()["id"], approve=True).json()["state"] == "approuvé"
    assert due(day)
    assert not due(date(2027, 9, 14))  # veille de la date d'effet : 180 jours s'appliquent encore
    values = {v["jurisdiction"]: v["value"] for v in parameter(client, "reverification_days", "2027-09-15")["values"]}
    assert values["PA"] == 90 and all(v == 180 for j, v in values.items() if j != "PA")


def test_jurisdiction_rules_are_versioned_and_replayed_ct_reg_06(client: TestClient) -> None:
    """Durée de validité et liste des substances interdites : nouvelle version après double approbation ; une demande
    rejouée à une date antérieure applique l'ancienne."""

    def approve(key: str, value: object) -> None:
        r = propose(client, key=key, jurisdiction="PA", value=value, effective_from="2027-09-15")
        assert r.status_code == 201, r.text
        assert decide(client, r.json()["id"], approve=True).json()["state"] == "approuvé"

    def sheet(ma: str, as_of: str) -> dict[str, Any]:
        return dict(client.get(f"/v1/authorisations/{ma}", params={"as_of": as_of}).json())

    def banned(as_of: str) -> bool:
        return any(b["rule"] == "RG-19" for b in sheet("amm-012", as_of)["assessment"]["banners"])

    # amm-006 : octroi le 2022-03-01, échéance calculée à 5 ans ; amm-012 contient de la colistine.
    assert sheet("amm-006", "2027-09-20")["assessment"]["status"] == "expirée, à confirmer"
    assert not banned("2027-09-20")
    unknown = propose(
        client, key="banned_substances", jurisdiction="PA", value=["inconnue"], effective_from="2027-09-15"
    )
    assert unknown.status_code == 422

    approve("validity_years", 10)
    approve("banned_substances", ["colistine"])

    now = sheet("amm-006", "2027-09-20")
    assert now["assessment"]["status"] == "valide" and now["assessment"]["expiry_date"] == "2032-03-01"
    assert banned("2027-09-20")
    replayed = sheet("amm-006", "2027-09-14")  # veille de la date d'effet : l'ancienne version s'applique
    assert replayed["assessment"]["status"] == "expirée, à confirmer"
    assert replayed["assessment"]["expiry_date"] == "2027-03-01"
    assert not banned("2027-09-14")

    params = client.get("/v1/admin/parameters", headers=as_user(AUDITOR), params={"as_of": "2027-09-15"}).json()
    values = {p["key"]: {v["jurisdiction"]: v for v in p["values"]} for p in params["parameters"]}
    assert values["validity_years"]["PA"] == {"jurisdiction": "PA", "value": 10, "is_default": False}
    assert values["validity_years"]["PB"] == {"jurisdiction": "PB", "value": 5, "is_default": True}
    assert values["banned_substances"]["PB"]["value"] == ["chloramphénicol"]
    assert values["banned_substances"]["PA"]["value"] == ["colistine"]
