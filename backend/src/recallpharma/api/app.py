from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import text

from recallpharma import observability
from recallpharma.api import admin, copilot, copilot_tools, curation, mfa, problems, reference, registry, spc
from recallpharma.db.session import session_factory


def create_app() -> FastAPI:
    app = FastAPI(
        title="RecallPharma API",
        version="0.1.0",
        description="Référentiel du médicament vétérinaire : statut calculé, preuves, délais d'attente, alertes.",
    )
    problems.install(app)
    observability.install(app)
    observability.register_collector(lambda: session_factory()())
    app.include_router(registry.router)
    app.include_router(reference.router)
    app.include_router(spc.router)
    app.include_router(curation.router)
    app.include_router(curation.me_router)
    app.include_router(admin.router)
    app.include_router(mfa.router)
    app.include_router(copilot.router)
    app.include_router(copilot_tools.router)

    @app.get("/health", tags=["exploitation"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["exploitation"])
    def ready() -> dict[str, str]:
        """Prête à servir : la base répond. Sonde de l'orchestrateur et du répartiteur de charge."""
        with session_factory()() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
