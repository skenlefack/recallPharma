"""Récepteur des alertes en développement et en recette (D11, CT-NF-18).

Alertmanager pousse chaque alerte vers `POST /alertmanager/{destinataire}` (astreinte, sécurité, réglementaire,
IA, équipe, direction). Le récepteur note l'heure de réception dans un fichier JSONL et sert la liste : la recette
mesure ainsi le délai entre la panne et l'arrivée de l'alerte chez son destinataire. Aucune base : il doit recevoir
l'alerte de panne de la base. En production, les mêmes routes pointent vers l'outil d'astreinte et la messagerie.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from fastapi import FastAPI
from pydantic import BaseModel

from recallpharma.config import get_settings

Destinataire = Literal["astreinte", "securite", "reglementaire", "ia", "equipe", "direction"]


class AlertIn(BaseModel):
    status: str
    labels: dict[str, str]
    annotations: dict[str, str] = {}
    startsAt: str


class WebhookIn(BaseModel):
    """Charge utile du récepteur « webhook » d'Alertmanager (version 4), réduite aux champs utiles."""

    status: str
    alerts: list[AlertIn]


class Notification(BaseModel):
    destinataire: str
    alertname: str
    status: str
    priorite: str | None
    objectif: str | None
    summary: str | None
    starts_at: str
    received_at: datetime


def create_app() -> FastAPI:
    app = FastAPI(title="RecallPharma : récepteur d'alertes", version="0.1.0")
    path = Path(get_settings().pager_file)
    lock = Lock()

    @app.post("/alertmanager/{destinataire}", status_code=202)
    def receive(destinataire: Destinataire, body: WebhookIn) -> dict[str, int]:
        now = datetime.now(UTC)
        rows = [
            Notification(
                destinataire=destinataire,
                alertname=a.labels.get("alertname", "?"),
                status=a.status,
                priorite=a.labels.get("priorite"),
                objectif=a.labels.get("objectif"),
                summary=a.annotations.get("summary"),
                starts_at=a.startsAt,
                received_at=now,
            )
            for a in body.alerts
        ]
        with lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                for r in rows:
                    f.write(r.model_dump_json() + "\n")
        return {"received": len(rows)}

    @app.get("/notifications", response_model=list[Notification])
    def notifications(destinataire: str | None = None, alertname: str | None = None) -> list[Any]:
        if not path.exists():
            return []
        out = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [
            n
            for n in out
            if (destinataire is None or n["destinataire"] == destinataire)
            and (alertname is None or n["alertname"] == alertname)
        ]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
