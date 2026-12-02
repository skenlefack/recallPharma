"""Observabilité (ADR-16, ENF-OBS-01) : traces OpenTelemetry, métriques Prometheus, identifiant de trace en réponse.

- Traces : chaque requête et chaque échange avec la base forment une trace, envoyée au collecteur OTLP quand
  `RECALLPHARMA_OTLP_ENDPOINT` est renseigné. L'identifiant de trace revient dans l'en-tête `X-Trace-Id` et dans
  le corps des erreurs 5xx : la plainte d'un utilisateur mène à la trace, et la trace à la panne.
- Métriques : `/metrics` (hors `/v1`, jamais relayé par le BFF). Durée et statut des requêtes par route, issue et
  durées du Copilot, et indicateurs lus dans la base au moment de la collecte (file de validation, fraîcheur,
  intégrité du journal, archivage des journaux de transactions).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, date, datetime
from threading import Lock
from typing import Any

from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import Engine, event, func, select, text

from recallpharma.config import get_settings
from recallpharma.domain.service_levels import business_days_between

log = logging.getLogger("recallpharma")

# --- Traces ----------------------------------------------------------------------------------------------------

_provider_lock = Lock()


def _provider() -> None:
    """Fournisseur de traces installé une fois par processus ; l'export n'a lieu que si un collecteur est déclaré."""
    with _provider_lock:
        if isinstance(trace.get_tracer_provider(), TracerProvider):
            return
        settings = get_settings()
        provider = TracerProvider(resource=Resource.create({"service.name": settings.service_name}))
        if settings.otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter(endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/traces")
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)


def instrument_engine(engine: Engine) -> None:
    """Une étape de trace par instruction SQL, et une pour l'échec de connexion, rattachées à la requête en cours.

    Écrit sur les événements de SQLAlchemy : l'instrumentation d'OpenTelemetry ne couvre pas SQLAlchemy 2.1."""
    _provider()
    tracer = trace.get_tracer("recallpharma.db")

    @event.listens_for(engine, "before_cursor_execute")
    def _start(conn: Any, cursor: Any, statement: str, params: Any, context: Any, executemany: bool) -> None:
        span = tracer.start_span(
            statement.split(None, 1)[0].upper() if statement.strip() else "SQL",
            kind=trace.SpanKind.CLIENT,
            attributes={"db.system": "postgresql", "db.statement": statement[:1000]},
        )
        if context is not None:
            context._recallpharma_span = span

    @event.listens_for(engine, "after_cursor_execute")
    def _end(conn: Any, cursor: Any, statement: str, params: Any, context: Any, executemany: bool) -> None:
        span = getattr(context, "_recallpharma_span", None)
        if span is not None:
            span.end()

    @event.listens_for(engine, "handle_error")
    def _error(ctx: Any) -> None:
        span = getattr(ctx.execution_context, "_recallpharma_span", None)
        if span is None:  # échec de connexion : aucune instruction n'a commencé
            span = tracer.start_span(
                "postgresql connect", kind=trace.SpanKind.CLIENT, attributes={"db.system": "postgresql"}
            )
        span.record_exception(ctx.original_exception)
        span.set_status(trace.Status(trace.StatusCode.ERROR, type(ctx.original_exception).__name__))
        span.end()


def trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def record_failure(exc: BaseException) -> str | None:
    """Rattache l'exception à la requête en cours (statut d'erreur de la trace) et renvoie l'identifiant de trace."""
    span = trace.get_current_span()
    span.record_exception(exc)
    span.set_status(trace.Status(trace.StatusCode.ERROR, type(exc).__name__))
    return trace_id()


# --- Métriques de requêtes et du Copilot -----------------------------------------------------------------------

# Seuils du D11 inclus dans les compartiments : 500 ms (fiche), 800 ms (recherche), 3 s et 15 s (Copilot).
HTTP_DURATION = Histogram(
    "recallpharma_http_request_duration_seconds",
    "Durée des requêtes de l'API, par route (gabarit) et statut",
    ["method", "route", "status"],
    buckets=(0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 2.0, 5.0),
)
COPILOT_QUESTIONS = Counter(
    "recallpharma_copilot_questions_total",
    "Questions posées au Copilot, par issue : reponse, abstention (conformes) ou echec",
    ["outcome"],
)
COPILOT_FIRST_CONTENT = Histogram(
    "recallpharma_copilot_first_content_seconds",
    "Délai jusqu'au premier contenu (bandeaux et tableau des enregistrements)",
    buckets=(0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 15.0, 30.0),
)
COPILOT_COMPLETE = Histogram(
    "recallpharma_copilot_complete_seconds",
    "Délai jusqu'à la réponse contrôlée complète",
    buckets=(1.0, 3.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0),
)


def _route(request: Request) -> str:
    route = request.scope.get("route")
    return str(getattr(route, "path", "inconnue"))


def install(app: FastAPI) -> None:
    _provider()
    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")

    @app.middleware("http")
    async def _measure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path == "/metrics":
            return await call_next(request)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            HTTP_DURATION.labels(request.method, _route(request), str(status)).observe(time.perf_counter() - start)
        if (tid := trace_id()) is not None:
            response.headers["X-Trace-Id"] = tid
        return response

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


# --- Indicateurs lus dans la base ------------------------------------------------------------------------------


class ServiceLevelCollector(Collector):
    """Lit la base à la collecte. Si elle ne répond pas, `recallpharma_database_up 0` est publié avec les dernières
    valeurs lues : la collecte réussit quand même, l'alerte de panne de la base part, et les autres alertes ne se
    déclarent pas résolues à tort. Le contrôle de la chaîne d'audit, coûteux, est gardé `audit_check_interval_s`
    secondes (contrôle nocturne au D11, plus fréquent ici)."""

    def __init__(self, session_factory: Callable[[], Any], today: Callable[[], date] | None = None) -> None:
        self._sessions = session_factory
        self._today = today or (lambda: datetime.now(UTC).date())
        self._audit: tuple[float, bool] | None = None
        self._last: list[GaugeMetricFamily] = []
        self._lock = Lock()

    def describe(self) -> list[Any]:
        return []  # collecte à la demande, sans enregistrement préalable des séries

    def collect(self) -> Iterator[GaugeMetricFamily]:
        up = GaugeMetricFamily("recallpharma_database_up", "La base répond (1) ou non (0)")
        try:
            values = self._read()
        except Exception as exc:  # toute panne de la base, quelle qu'en soit la forme
            log.warning("collecte des indicateurs : base injoignable (%s)", type(exc).__name__)
            up.add_metric([], 0)
            yield up
            yield from self._last
            return
        self._last = values
        up.add_metric([], 1)
        yield up
        yield from values

    def _read(self) -> list[GaugeMetricFamily]:
        from recallpharma.db import models as m
        from recallpharma.db.audit import verify_chain
        from recallpharma.db.documents import cited_by_published
        from recallpharma.domain.curation import FINAL_STATES

        today = self._today()
        out: list[GaugeMetricFamily] = []
        with self._sessions() as db:
            oldest = db.scalar(
                select(func.min(m.Proposal.created_at)).where(m.Proposal.state.notin_([s.value for s in FINAL_STATES]))
            )
            g = GaugeMetricFamily(
                "recallpharma_validation_oldest_task_business_days",
                "Âge, en jours ouvrés, de la proposition la plus ancienne encore dans le circuit de validation",
            )
            g.add_metric([], business_days_between(oldest.date(), today) if oldest else 0)
            out.append(g)

            # Seule la dernière édition compte : une édition remplacée n'a plus à être publiée.
            replaced = select(m.SourceDocument.replaces_document_id).where(
                m.SourceDocument.replaces_document_id.is_not(None)
            )
            official = db.execute(
                select(m.SourceDocument.id, m.SourceDocument.document_date)
                .where(m.SourceDocument.nature == "officielle", m.SourceDocument.id.notin_(replaced))
                .order_by(m.SourceDocument.document_date)
            )
            unpublished = next((d for i, d in official if not cited_by_published(db, i)), None)
            g = GaugeMetricFamily(
                "recallpharma_freshness_oldest_unpublished_business_days",
                "Âge, en jours ouvrés depuis sa date, du document officiel le plus ancien qui n'est source d'aucune "
                "fiche publiée",
            )
            g.add_metric([], business_days_between(unpublished, today) if unpublished else 0)
            out.append(g)

            with self._lock:
                interval = get_settings().audit_check_interval_s
                if self._audit is None or time.time() - self._audit[0] > interval:
                    self._audit = (time.time(), verify_chain(db) is None)
                checked_at, intact = self._audit
            g = GaugeMetricFamily("recallpharma_audit_chain_intact", "Chaîne du journal d'audit intacte (1) ou non")
            g.add_metric([], 1 if intact else 0)
            out.append(g)
            g = GaugeMetricFamily("recallpharma_audit_chain_checked_timestamp_seconds", "Dernier contrôle de la chaîne")
            g.add_metric([], checked_at)
            out.append(g)

            archived = db.execute(text("SELECT last_archived_time FROM pg_stat_archiver")).scalar()
            if archived is not None:  # absent tant que l'archivage continu n'est pas activé
                g = GaugeMetricFamily(
                    "recallpharma_wal_last_archived_timestamp_seconds", "Dernier journal de transactions archivé"
                )
                g.add_metric([], archived.timestamp())
                out.append(g)
        return out


_collector: ServiceLevelCollector | None = None


def register_collector(session_factory: Callable[[], Any]) -> ServiceLevelCollector:
    """Un seul collecteur par processus : les applications recréées (tests) le remplacent."""
    global _collector
    if _collector is not None:
        REGISTRY.unregister(_collector)
    _collector = ServiceLevelCollector(session_factory)
    REGISTRY.register(_collector)
    return _collector
