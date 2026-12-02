"""Erreurs au format RFC 9457 (application/problem+json), sans détail interne."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from recallpharma import observability
from recallpharma.db.audit import record
from recallpharma.db.session import session_factory
from recallpharma.domain.curation import ScopeError, WorkflowError

PROBLEM = "application/problem+json"
log = logging.getLogger("recallpharma")

WORKFLOW_STATUS = {
    "not_found": 404,
    "unknown_account": 401,
    "forbidden": 403,
    "tech_admin_cannot_validate": 403,
    "not_preparer": 403,
    "same_person": 403,
    "arbiter_involved": 403,
    "out_of_scope": 403,
    "invalid_state": 409,
    "stale_revision": 409,
}


class Problem(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str | None = None, **extra: Any) -> None:
        self.status, self.code, self.title, self.detail, self.extra = status, code, title, detail, extra


def _response(status: int, code: str, title: str, detail: str | None, instance: str, **extra: Any) -> JSONResponse:
    body = {
        "type": f"https://recallpharma.example/problems/{code}",
        "title": title,
        "status": status,
        "instance": instance,
        **({"detail": detail} if detail else {}),
        **extra,
    }
    return JSONResponse(body, status_code=status, media_type=PROBLEM)


def _record_refusal(exc: ScopeError, method: str, path: str) -> None:
    """La transaction de la requête est annulée : le refus s'écrit au journal dans la sienne (CT-ADM-01)."""
    with session_factory()() as session, session.begin():
        record(
            session,
            actor=exc.actor_id,
            action="refus:hors_perimetre",
            object_type="juridiction",
            object_id=exc.jurisdiction,
            after={"requete": f"{method} {path}"},
            reason=exc.message,
        )


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def _problem(request: Request, exc: Problem) -> JSONResponse:
        return _response(exc.status, exc.code, exc.title, exc.detail, request.url.path, **exc.extra)

    @app.exception_handler(WorkflowError)
    async def _workflow(request: Request, exc: WorkflowError) -> JSONResponse:
        if isinstance(exc, ScopeError):
            await run_in_threadpool(_record_refusal, exc, request.method, request.url.path)
        return _response(WORKFLOW_STATUS.get(exc.code, 422), exc.code, exc.message, None, request.url.path)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _response(exc.status_code, "http", str(exc.detail), None, request.url.path)

    @app.exception_handler(OperationalError)
    async def _database_down(request: Request, exc: OperationalError) -> JSONResponse:
        """Base injoignable (CT-NF-18) : 503 avec l'identifiant de trace, qui relie la plainte à la panne."""
        tid = observability.record_failure(exc)
        log.error("base injoignable : %s %s (trace %s) : %s", request.method, request.url.path, tid, type(exc).__name__)
        response = _response(
            503,
            "database_unavailable",
            "Service momentanément indisponible",
            "La base de données ne répond pas. Réessayer dans quelques instants.",
            request.url.path,
            trace_id=tid,
        )
        response.headers["Retry-After"] = "30"
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return _response(422, "validation", "Requête invalide", None, request.url.path, errors=errors)
