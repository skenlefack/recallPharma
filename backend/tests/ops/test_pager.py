"""Récepteur des alertes : chaque notification d'Alertmanager est notée avec son heure de réception."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recallpharma.config import get_settings


@pytest.fixture
def pager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RECALLPHARMA_PAGER_FILE", str(tmp_path / "notifications.jsonl"))
    get_settings.cache_clear()
    from recallpharma.pager.app import create_app

    client = TestClient(create_app())
    get_settings.cache_clear()
    return client


def webhook(alertname: str, status: str = "firing", **labels: str) -> dict[str, object]:
    return {
        "version": "4",
        "status": status,
        "receiver": "astreinte",
        "alerts": [
            {
                "status": status,
                "labels": {"alertname": alertname, **labels},
                "annotations": {"summary": f"{alertname} (test)"},
                "startsAt": "2026-12-02T08:00:00Z",
            }
        ],
    }


def test_notifications_are_kept_per_recipient(pager: TestClient) -> None:
    assert pager.get("/notifications").json() == []
    r = pager.post("/alertmanager/astreinte", json=webhook("BaseIndisponible", priorite="P1", objectif="x"))
    assert r.status_code == 202 and r.json() == {"received": 1}
    pager.post("/alertmanager/securite", json=webhook("ChaineAudit", priorite="P1"))
    pager.post("/alertmanager/astreinte", json=webhook("BaseIndisponible", status="resolved"))

    mine = pager.get("/notifications", params={"destinataire": "astreinte"}).json()
    assert [(n["alertname"], n["status"]) for n in mine] == [
        ("BaseIndisponible", "firing"),
        ("BaseIndisponible", "resolved"),
    ]
    assert mine[0]["priorite"] == "P1" and mine[0]["summary"] == "BaseIndisponible (test)" and mine[0]["received_at"]
    assert [n["destinataire"] for n in pager.get("/notifications", params={"alertname": "ChaineAudit"}).json()] == [
        "securite"
    ]
    assert pager.post("/alertmanager/inconnu", json=webhook("X")).status_code == 422
