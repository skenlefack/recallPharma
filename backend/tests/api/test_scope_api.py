"""Validateur limité à une juridiction (CT-ADM-01) : écriture refusée hors périmètre, refus journalisé."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from recallpharma.admin.directory import MemoryDirectory, get_directory
from tests.api.test_curation_api import new_payload, provenance, upload

pytestmark = pytest.mark.db

A, FUNCTIONAL, AUDITOR, LEAD = "cpt-06", "cpt-09", "cpt-11", "cpt-15"


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


@pytest.fixture(scope="module")
def scoped(client: TestClient) -> Iterator[str]:
    """CT-ADM-01, première étape : un validateur limité au Pays A, créé par l'administrateur fonctionnel."""
    client.app.dependency_overrides[get_directory] = MemoryDirectory  # type: ignore[attr-defined]
    body: dict[str, Any] = {
        "login": "validateur.pa@exemple.fr",
        "display_name": "Validateur PA",
        "roles": ["Validateur"],
    }
    bad = client.post("/v1/admin/accounts", headers=as_user(FUNCTIONAL), json={**body, "jurisdictions": ["ZZ"]})
    assert bad.status_code == 422
    r = client.post("/v1/admin/accounts", headers=as_user(FUNCTIONAL), json={**body, "jurisdictions": ["PA"]})
    assert r.status_code == 201, r.text
    assert r.json()["jurisdictions"] == ["PA"]
    yield r.json()["id"]
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def refusals(client: TestClient, actor: str) -> list[dict[str, Any]]:
    events = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_type": "juridiction"}).json()
    return [e for e in events["events"] if e["actor"] == actor and e["action"] == "refus:hors_perimetre"]


def test_scoped_validator_cannot_write_outside_ct_adm_01(client: TestClient, scoped: str) -> None:
    me = client.get("/v1/me", headers=as_user(scoped)).json()
    assert me["jurisdictions"] == ["PA"] and me["can_curate"] is True
    doc = upload(client, b"%PDF-1.7 decision PB fictive").json()["id"]
    pb = {**new_payload(), "jurisdiction": "PB", "ma_number": "PB-V-2027-0200"}

    # Création, mise à jour d'une AMM du Pays B, changement de juridiction : refusés par l'API.
    r = client.post("/v1/curation/proposals", headers=as_user(scoped), json={"payload": pb, "provenance": {}})
    assert r.status_code == 403 and r.json()["type"].endswith("/out_of_scope"), r.text
    assert "PB" in r.json()["title"]
    pb_ma = client.get("/v1/admin/authorisations", headers=as_user(AUDITOR), params={"jurisdiction": "PB"}).json()
    assert (
        client.post(f"/v1/curation/authorisations/{pb_ma[0]['id']}/proposals", headers=as_user(scoped)).status_code
        == 403
    )
    mine = client.post(
        "/v1/curation/proposals",
        headers=as_user(scoped),
        json={"payload": {**new_payload(), "ma_number": "PA-V-2027-0200"}, "provenance": {}},
    )
    assert mine.status_code == 201, mine.text
    moved = client.put(
        f"/v1/curation/proposals/{mine.json()['id']}",
        headers=as_user(scoped),
        json={"payload": pb, "provenance": {}, "expected_revision": 1},
    )
    assert moved.status_code == 403

    # Une proposition du Pays B préparée par un validateur sans restriction : pas de validation hors périmètre.
    other = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": pb, "provenance": provenance(doc)}
    )
    assert other.status_code == 201, other.text
    pid = other.json()["id"]
    assert client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A)).status_code == 200
    view = client.post(f"/v1/curation/proposals/{pid}/fields/ma_number/source-view", headers=as_user(scoped))
    assert view.status_code == 403
    approve = client.post(
        f"/v1/curation/proposals/{pid}/first-validation",
        headers=as_user(scoped),
        json={"approve": False, "reason": "renvoi tenté hors périmètre"},
    )
    assert approve.status_code == 403
    assert (
        client.get(f"/v1/curation/proposals/{pid}", headers=as_user(scoped)).json()["state"] == "en première validation"
    )

    # Alerte sur le Pays B par un évaluateur limité au Pays A : refusée aussi.
    client.put(
        f"/v1/admin/accounts/{LEAD}/jurisdictions",
        headers=as_user(FUNCTIONAL),
        json={"jurisdictions": ["PA"], "reason": "test du journal"},
    )
    alert = {
        "type": "information de sécurité",
        "level": "gris",
        "jurisdictions": ["PA", "PB"],
        "text": "Alerte fictive.",
    }
    assert client.post("/v1/admin/alerts", headers=as_user(LEAD), json=alert).status_code == 403
    client.put(
        f"/v1/admin/accounts/{LEAD}/jurisdictions",
        headers=as_user(FUNCTIONAL),
        json={"jurisdictions": [], "reason": "test du journal"},
    )

    # Chaque refus est au journal, bien que la transaction de la requête ait été annulée.
    logged = refusals(client, scoped)
    assert len(logged) == 5
    assert {e["object_id"] for e in logged} == {"PB"}
    assert logged[0]["after"]["requete"] == f"POST /v1/curation/proposals/{pid}/first-validation"
    assert len(refusals(client, LEAD)) == 1
    chain = client.get("/v1/admin/overview", headers=as_user(FUNCTIONAL)).json()["audit_chain_intact"]
    assert chain is True


def test_scope_change_is_audited_and_takes_effect(client: TestClient, scoped: str) -> None:
    pb = {**new_payload(), "jurisdiction": "PB", "ma_number": "PB-V-2027-0300"}
    r = client.put(
        f"/v1/admin/accounts/{scoped}/jurisdictions",
        headers=as_user(A),
        json={"jurisdictions": [], "reason": "test du journal"},
    )
    assert r.status_code == 403
    r = client.put(
        f"/v1/admin/accounts/{scoped}/jurisdictions",
        headers=as_user(FUNCTIONAL),
        json={"jurisdictions": ["PA", "PB"], "reason": "test du journal"},
    )
    assert r.json()["jurisdictions"] == ["PA", "PB"]
    assert (
        client.post(
            "/v1/curation/proposals", headers=as_user(scoped), json={"payload": pb, "provenance": {}}
        ).status_code
        == 201
    )
    events = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_type": "account"}).json()["events"]
    change = next(e for e in events if e["action"] == "account.scope_changed" and e["object_id"] == scoped)
    assert change["before"] == {"jurisdictions": ["PA"]} and change["after"] == {"jurisdictions": ["PA", "PB"]}
