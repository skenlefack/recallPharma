"""CT-ADM-03 : dix écritures figurent au journal avec auteur, valeur avant, valeur après et motif ; une entrée
modifiée directement dans la base est détectée par le contrôle de la chaîne (EXF-ADM-03, ENF-SEC-03)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from recallpharma.admin.directory import MemoryDirectory, get_directory
from recallpharma.db.session import session_factory

pytestmark = pytest.mark.db

FUNCTIONAL, SECOND, LEAD, VALIDATOR, AUDITOR = "cpt-09", "cpt-14", "cpt-07", "cpt-06", "cpt-11"


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


@pytest.fixture
def directory(client: TestClient) -> Iterator[MemoryDirectory]:
    memory = MemoryDirectory()
    client.app.dependency_overrides[get_directory] = lambda: memory  # type: ignore[attr-defined]
    yield memory
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def ok(r: Any) -> dict[str, Any]:
    assert r.status_code in (200, 201), r.text
    return dict(r.json())


def integrity(client: TestClient) -> dict[str, Any]:
    return ok(client.get("/v1/admin/audit/integrity", headers=as_user(AUDITOR)))


def test_ten_writes_are_journaled_and_tampering_is_detected(client: TestClient, directory: MemoryDirectory) -> None:
    def admin(method: str, path: str, user: str = FUNCTIONAL, **body: Any) -> dict[str, Any]:
        return ok(client.request(method, f"/v1/admin{path}", headers=as_user(user), json=body))

    start = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"limit": 1}).json()["events"][0]["seq"]
    # Sans motif, une modification de compte est refusée (RG-33).
    refused = client.put("/v1/admin/accounts/cpt-11/roles", headers=as_user(FUNCTIONAL), json={"roles": ["Auditeur"]})
    assert refused.status_code == 422

    account = admin(
        "POST",
        "/accounts",
        login="audit.recette@exemple.fr",
        display_name="Recette Audit",
        roles=["Validateur"],
        reason="Arrivée d'un validateur (recette)",
    )["id"]
    aid = f"/accounts/{account}"
    admin("PUT", f"{aid}/roles", roles=["Validateur", "Auditeur"], reason="Mission d'audit interne")
    admin("PUT", f"{aid}/jurisdictions", jurisdictions=["PA"], reason="Affecté au Pays A")
    admin("POST", f"{aid}/active", active=False, reason="Congé de longue durée")
    admin("POST", f"{aid}/active", active=True, reason="Retour de congé")
    alert = admin(
        "POST",
        "/alerts",
        LEAD,
        type="information de sécurité",
        level="gris",
        jurisdictions=["PA"],
        text="Information de sécurité fictive pour la recette du journal.",
        reason="Note de l'autorité du Pays A (recette)",
    )["id"]
    admin("POST", f"/alerts/{alert}/control", VALIDATOR, approve=True, reason="Note de l'autorité relue")
    change = admin(
        "POST",
        "/parameters/changes",
        key="reverification_days",
        jurisdiction="PB",
        value=200,
        effective_from="2031-01-01",
        reason="Allongement demandé par l'autorité",
    )["id"]
    admin("POST", f"/parameters/changes/{change}/decision", SECOND, approve=False, reason="Délai non justifié")
    admin("PUT", f"{aid}/roles", roles=["Validateur"], reason="Fin de la mission d'audit")

    events = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"limit": 10}).json()["events"]
    assert [e["seq"] for e in events] == list(range(start + 10, start, -1))  # dix écritures, dix maillons
    assert [e["action"] for e in reversed(events)] == [
        "account.created",
        "account.roles_changed",
        "account.scope_changed",
        "account.deactivated",
        "account.activated",
        "alert.proposed",
        "alert.published",
        "parameter.proposed",
        "parameter.rejected",
        "account.roles_changed",
    ]
    for e in events:
        assert e["actor"] in (FUNCTIONAL, SECOND, LEAD, VALIDATOR) and e["reason"] and e["after"]
        created = e["action"] in ("account.created", "alert.proposed", "parameter.proposed")
        assert (e["before"] is None) == created  # une création n'a pas de valeur avant
    deactivated = next(e for e in events if e["action"] == "account.deactivated")
    assert (deactivated["before"], deactivated["after"]) == ({"active": True}, {"active": False})
    assert deactivated["reason"] == "Congé de longue durée"

    # Recherche par objet, auteur et période ; export CSV avec les empreintes.
    mine = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"object_id": account}).json()["events"]
    assert len(mine) == 6
    by_lead = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"who": LEAD, "since": "2020-01-01"})
    assert [e["action"] for e in by_lead.json()["events"][:1]] == ["alert.proposed"]
    future = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"since": "2099-01-01"})
    assert future.json()["events"] == []
    past = client.get("/v1/admin/audit", headers=as_user(AUDITOR), params={"until": "2020-01-01"})
    assert past.json()["events"] == []
    export = client.get("/v1/admin/audit/export", headers=as_user(AUDITOR), params={"object_id": account})
    assert export.headers["content-type"].startswith("text/csv")
    assert "attachment" in export.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(export.text.lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 6 and rows[0]["action"] == "account.created"
    assert rows[3]["before"] == '{"active": true}' and all(len(r["hash"]) == 64 for r in rows)
    assert client.get("/v1/admin/audit/export", headers=as_user("cpt-01")).status_code == 403

    assert integrity(client)["intact"] is True
    target = deactivated["seq"]
    with session_factory()() as session:
        # Le journal est en ajout seul : une modification ordinaire est refusée par la base.
        with pytest.raises(DBAPIError, match="Ajout seul"):
            session.execute(text("UPDATE integration.audit_event SET reason = 'x' WHERE seq = :s"), {"s": target})
        session.rollback()
        # Altération par un administrateur de la base qui lève la protection : le contrôle la détecte.
        session.execute(text("ALTER TABLE integration.audit_event DISABLE TRIGGER audit_event_append_only"))
        session.execute(
            text("UPDATE integration.audit_event SET reason = 'Départ volontaire' WHERE seq = :s"), {"s": target}
        )
        session.commit()
        try:
            report = integrity(client)
            assert report["intact"] is False and report["first_broken_seq"] == target
            assert report["events"] >= start + 10
            assert client.get("/v1/admin/overview", headers=as_user(AUDITOR)).json()["audit_chain_intact"] is False
        finally:
            session.execute(
                text("UPDATE integration.audit_event SET reason = 'Congé de longue durée' WHERE seq = :s"),
                {"s": target},
            )
            session.execute(text("ALTER TABLE integration.audit_event ENABLE TRIGGER audit_event_append_only"))
            session.commit()
    assert integrity(client)["intact"] is True
