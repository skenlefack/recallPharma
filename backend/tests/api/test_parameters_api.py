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
