"""Administration : droits par rôle, comptes synchronisés avec l'annuaire, alertes, journal d'audit."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from recallpharma.admin.directory import MemoryDirectory, get_directory

pytestmark = pytest.mark.db

FUNCTIONAL, TECH, AUDITOR, PV, VISITOR = "cpt-09", "cpt-10", "cpt-11", "cpt-08", "cpt-01"
LEAD, SECOND_LEAD, VALIDATOR = "cpt-07", "cpt-15", "cpt-06"


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


@pytest.fixture
def directory(client: TestClient) -> Iterator[MemoryDirectory]:
    memory = MemoryDirectory()
    client.app.dependency_overrides[get_directory] = lambda: memory  # type: ignore[attr-defined]
    yield memory
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_admin_space_closed_to_other_roles(client: TestClient) -> None:
    assert client.get("/v1/admin/overview", headers=as_user(VISITOR)).status_code == 403
    for user in (FUNCTIONAL, TECH, AUDITOR, PV):
        assert client.get("/v1/admin/overview", headers=as_user(user)).status_code == 200


def test_overview_counts(client: TestClient) -> None:
    o = client.get("/v1/admin/overview", headers=as_user(FUNCTIONAL)).json()
    assert o["authorisations"]["publiée"] > 0
    assert sum(o["statuses"].values()) == o["authorisations"]["publiée"]
    assert o["alerts_open"]["rouge"] >= 1
    assert o["audit_chain_intact"] is True
    assert set(o["permissions"]) == {"comptes", "parametres"}  # alertes : responsable réglementaire
    assert client.get("/v1/admin/overview", headers=as_user(AUDITOR)).json()["permissions"] == []


def test_account_lifecycle_is_audited(client: TestClient, directory: MemoryDirectory) -> None:
    body = {"login": "Nouvel.Agent@exemple.fr", "display_name": "Nouvel Agent", "roles": ["Validateur"]}
    assert client.post("/v1/admin/accounts", headers=as_user(AUDITOR), json=body).status_code == 403
    r = client.post("/v1/admin/accounts", headers=as_user(TECH), json=body)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["login"] == "nouvel.agent@exemple.fr"
    assert len(created["temporary_password"]) >= 12
    assert directory.users["nouvel.agent@exemple.fr"]["roles"] == ["Validateur"]
    assert client.post("/v1/admin/accounts", headers=as_user(TECH), json=body).status_code == 409

    aid = created["id"]
    r = client.put(
        f"/v1/admin/accounts/{aid}/roles",
        headers=as_user(FUNCTIONAL),
        json={"roles": ["Auditeur"], "reason": "test du journal"},
    )
    assert r.json()["roles"] == ["Auditeur"]
    assert directory.users["nouvel.agent@exemple.fr"]["roles"] == ["Auditeur"]
    bad = client.put(
        f"/v1/admin/accounts/{aid}/roles",
        headers=as_user(FUNCTIONAL),
        json={"roles": ["Roi"], "reason": "test du journal"},
    )
    assert bad.status_code == 422

    r = client.post(
        f"/v1/admin/accounts/{aid}/active",
        headers=as_user(FUNCTIONAL),
        json={"active": False, "reason": "test du journal"},
    )
    assert r.json()["active"] is False
    assert directory.users["nouvel.agent@exemple.fr"]["enabled"] is False
    r = client.post(
        f"/v1/admin/accounts/{aid}/password-reset", headers=as_user(TECH), json={"reason": "test du journal"}
    )
    assert r.json()["temporary_password"] == directory.users["nouvel.agent@exemple.fr"]["password"]

    actions = [
        e["action"]
        for e in client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_type": "account"}).json()[
            "events"
        ]
    ]
    assert actions[:4] == ["account.password_reset", "account.deactivated", "account.roles_changed", "account.created"]


def test_admin_cannot_lock_themself_out(client: TestClient, directory: MemoryDirectory) -> None:
    r = client.post(
        f"/v1/admin/accounts/{TECH}/active", headers=as_user(TECH), json={"active": False, "reason": "test du journal"}
    )
    assert r.status_code == 409
    r = client.put(
        f"/v1/admin/accounts/{TECH}/roles",
        headers=as_user(TECH),
        json={"roles": ["Auditeur"], "reason": "test du journal"},
    )
    assert r.status_code == 409


def test_alert_published_after_a_second_check_ct_alr_01(client: TestClient) -> None:
    """Le responsable réglementaire propose ; un second validateur contrôle ; un validateur seul ne publie rien."""
    body = {
        "type": "rappel de lot",
        "level": "rouge",
        "jurisdictions": ["PA"],
        "authorisation_ids": ["amm-001"],
        "batch_numbers": ["L99-0001"],
        "text": "Rappel du lot L99-0001 de Produit-001 (alerte fictive de test).",
    }
    for user in (VALIDATOR, AUDITOR, FUNCTIONAL, PV, TECH):  # validateur seul, administrateurs : refusés
        assert client.post("/v1/admin/alerts", headers=as_user(user), json=body).status_code == 403, user
    assert (
        client.post("/v1/admin/alerts", headers=as_user(LEAD), json=dict(body, jurisdictions=["ZZ"])).status_code == 422
    )

    r = client.post("/v1/admin/alerts", headers=as_user(LEAD), json=body)
    assert r.status_code == 201, r.text
    alert = r.json()
    assert (alert["state"], alert["proposed_by"], alert["checked_by"]) == ("en attente de contrôle", LEAD, None)

    def public() -> set[str]:
        return {a["id"] for a in client.get("/v1/alerts").json()}

    def on_sheet() -> bool:
        sheet = client.get("/v1/authorisations/amm-001", params={"as_of": "2027-09-07"}).json()
        return any(a["id"] == alert["id"] for a in sheet["alerts"])

    def batch() -> str:
        r = client.post("/v1/batch-check", json={"authorisation_id": "amm-001", "batch_number": "L99-0001"})
        return str(r.json()["answer"])

    # Tant qu'elle attend son contrôle, l'alerte ne paraît nulle part.
    assert alert["id"] not in public() and not on_sheet() and batch() == "aucun rappel publié connu"
    pending = client.get("/v1/admin/alerts", headers=as_user(VALIDATOR), params={"state": "en attente de contrôle"})
    assert alert["id"] in {a["id"] for a in pending.json()}

    url = f"/v1/admin/alerts/{alert['id']}"
    assert client.post(f"{url}/control", headers=as_user(LEAD), json={"approve": True}).status_code == 403  # l'auteur
    assert client.post(f"{url}/control", headers=as_user(FUNCTIONAL), json={"approve": True}).status_code == 403
    assert client.post(f"{url}/close", headers=as_user(LEAD), json={"reason": "pas encore publiée"}).status_code == 409
    checked = client.post(f"{url}/control", headers=as_user(VALIDATOR), json={"approve": True}).json()
    assert (checked["state"], checked["checked_by"], checked["published_at"]) == ("publiée", VALIDATOR, "2027-09-07")
    assert client.post(f"{url}/control", headers=as_user(SECOND_LEAD), json={"approve": True}).status_code == 409
    assert alert["id"] in public() and on_sheet() and batch() == "lot visé par un rappel publié"

    audit = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_id": alert["id"]}).json()["events"]
    assert [(e["action"], e["actor"]) for e in reversed(audit)] == [
        ("alert.proposed", LEAD),
        ("alert.published", VALIDATOR),
    ]

    # Seul le responsable réglementaire clôt, avec motif.
    assert client.post(f"{url}/close", headers=as_user(FUNCTIONAL), json={"reason": "Lot conforme"}).status_code == 403
    r = client.post(f"{url}/close", headers=as_user(LEAD), json={"reason": "Lot retrouvé conforme"})
    assert r.json()["closed_at"] == "2027-09-07"
    assert client.post(f"{url}/close", headers=as_user(LEAD), json={"reason": "encore"}).status_code == 409


def test_rejected_alert_is_never_published(client: TestClient) -> None:
    body = {
        "type": "produit signalé falsifié ou sous-norme",
        "level": "rouge",
        "jurisdictions": ["PA"],
        "unlisted_product": "Produit-X (fictif)",
        "text": "Signalement non confirmé d'un produit falsifié (alerte fictive de test).",
    }
    alert = client.post("/v1/admin/alerts", headers=as_user(LEAD), json=body).json()
    url = f"/v1/admin/alerts/{alert['id']}/control"
    assert client.post(url, headers=as_user(SECOND_LEAD), json={"approve": False}).status_code == 422  # sans motif
    reason = "Signalement non recoupé par l'autorité"
    rejected = client.post(url, headers=as_user(SECOND_LEAD), json={"approve": False, "reason": reason}).json()
    assert (rejected["state"], rejected["check_reason"]) == ("rejetée", reason)
    assert alert["id"] not in {a["id"] for a in client.get("/v1/alerts").json()}


def test_authorisations_include_unpublished(client: TestClient) -> None:
    rows = client.get("/v1/admin/authorisations", headers=as_user(AUDITOR)).json()
    states = {r["publication_state"] for r in rows}
    assert "publiée" in states and len(states) > 1
    assert all(r["status"] is None for r in rows if r["publication_state"] != "publiée")
    pa = client.get(
        "/v1/admin/authorisations", headers=as_user(AUDITOR), params={"jurisdiction": "PA", "q": "produit-001"}
    ).json()
    assert pa and all(r["jurisdiction"] == "PA" for r in pa)


def test_audit_pagination(client: TestClient) -> None:
    first = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"limit": 2}).json()
    assert len(first["events"]) == 2
    if first["next_before"] is not None:
        second = client.get(
            "/v1/admin/audit", headers=as_user(AUDITOR), params={"limit": 2, "before": first["next_before"]}
        ).json()
        assert second["events"][0]["seq"] < first["events"][-1]["seq"]
