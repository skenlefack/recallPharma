"""CT-NF-18 (ENF-OBS-01), partie applicative : métriques des objectifs de service, et panne de la base reliée à la
requête par sa trace. L'acheminement des alertes est testé dans tests/ops/test_alerting.py."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import create_engine

from recallpharma.db import models as m
from recallpharma.db import session as db_session
from recallpharma.observability import ServiceLevelCollector, instrument_engine

pytestmark = pytest.mark.db
FRESHNESS = "recallpharma_freshness_oldest_unpublished_business_days"


def metrics(client: TestClient) -> dict[str, list[tuple[dict[str, str], float]]]:
    r = client.get("/metrics")
    assert r.status_code == 200
    out: dict[str, list[tuple[dict[str, str], float]]] = {}
    for family in text_string_to_metric_families(r.text):
        for sample in family.samples:
            out.setdefault(sample.name, []).append((sample.labels, sample.value))
    return out


def value(samples: dict[str, list[tuple[dict[str, str], float]]], name: str, **labels: str) -> float:
    return sum(v for lab, v in samples.get(name, []) if all(lab.get(k) == x for k, x in labels.items()))


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield exporter
    exporter.shutdown()


@pytest.fixture
def scraped(client: TestClient) -> None:
    """Une collecte réussie avant la panne : le collecteur garde ces dernières valeurs."""
    assert value(metrics(client), "recallpharma_database_up") == 1


@pytest.fixture
def database_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """Panne de la base : l'API se connecte à un port où rien n'écoute."""
    dead = create_engine("postgresql+psycopg://x:x@127.0.0.1:9/x", connect_args={"connect_timeout": 1})
    instrument_engine(dead)  # comme tout moteur créé par get_engine
    monkeypatch.setattr(db_session, "get_engine", lambda: dead)


def test_requests_are_measured_by_route_and_carry_their_trace_id(
    client: TestClient, spans: InMemorySpanExporter
) -> None:
    before = metrics(client)
    r = client.get("/v1/search", params={"q": "amoxicilline"})
    assert r.status_code == 200 and len(r.headers["X-Trace-Id"]) == 32
    steps = [x for x in spans.get_finished_spans() if format(x.context.trace_id, "032x") == r.headers["X-Trace-Id"]]
    assert any(x.attributes and x.attributes.get("db.system") == "postgresql" for x in steps)  # requêtes SQL tracées
    client.get("/v1/authorisations/amm-001")
    after = metrics(client)
    name = "recallpharma_http_request_duration_seconds_count"
    for route in ("/v1/search", "/v1/authorisations/{authorisation_id}"):  # gabarit, jamais l'identifiant
        assert value(after, name, route=route, status="200") == value(before, name, route=route, status="200") + 1
    assert not any(lab.get("route") == "/v1/authorisations/amm-001" for lab, _ in after[name])
    buckets = {lab["le"] for lab, _ in after["recallpharma_http_request_duration_seconds_bucket"]}
    assert {"0.5", "0.8"} <= buckets  # seuils du D11 : fiche et recherche


def test_service_level_gauges_are_read_from_the_database(client: TestClient) -> None:
    samples = metrics(client)
    assert value(samples, "recallpharma_database_up") == 1
    assert value(samples, "recallpharma_audit_chain_intact") == 1
    assert value(samples, "recallpharma_audit_chain_checked_timestamp_seconds") > 0
    assert value(samples, "recallpharma_validation_oldest_task_business_days") >= 0
    assert value(samples, "recallpharma_freshness_oldest_unpublished_business_days") >= 0


def test_freshness_counts_an_official_document_that_no_published_sheet_cites(client: TestClient) -> None:
    def freshness(today: date) -> float:
        collector = ServiceLevelCollector(lambda: db_session.session_factory()(), today=lambda: today)
        return next(f.samples[0].value for f in collector.collect() if f.name == FRESHNESS)

    with db_session.session_factory()() as db, db.begin():
        db.add(
            m.SourceDocument(
                nature="officielle",
                title="Décision de suspension, jamais publiée (test de fraîcheur)",
                document_date=date(2030, 3, 4),  # lundi, postérieur à tout document du jeu A10
                latest_edition=True,
            )
        )
    # Les documents plus anciens sont tous publiés, ou plus anciens encore : l'écart vaut au moins celui du nouveau.
    assert freshness(date(2030, 3, 18)) >= 10
    assert freshness(date(2030, 3, 4)) >= 0


def test_database_outage_answers_503_and_the_trace_links_the_request_to_the_failure(
    client: TestClient, spans: InMemorySpanExporter, scraped: None, database_down: None
) -> None:
    r = client.get("/v1/authorisations/amm-001")
    assert r.status_code == 503
    body = r.json()
    assert body["type"].endswith("/database_unavailable") and r.headers["Retry-After"] == "30"
    assert body["trace_id"] == r.headers["X-Trace-Id"]

    # La trace de cette requête porte la panne : statut d'erreur et exception de connexion.
    mine = [s for s in spans.get_finished_spans() if format(s.context.trace_id, "032x") == body["trace_id"]]
    server = next(s for s in mine if s.parent is None)
    assert server.status.status_code == trace.StatusCode.ERROR
    assert (
        server.attributes is not None and server.attributes.get("http.route") == "/v1/authorisations/{authorisation_id}"
    )
    assert any(e.name == "exception" and "OperationalError" in str(e.attributes) for e in server.events)
    connect = next(s for s in mine if s.name == "postgresql connect")  # l'étape qui a échoué, dans la même trace
    assert connect.status.status_code == trace.StatusCode.ERROR and connect.parent is not None

    # La collecte réussit quand même et annonce la panne : l'alerte BaseIndisponible peut partir.
    samples = metrics(client)
    assert value(samples, "recallpharma_database_up") == 0
    # Dernières valeurs lues republiées : les autres alertes ne passent pas à « résolue » pendant la panne.
    assert "recallpharma_audit_chain_intact" in samples and FRESHNESS in samples
    assert value(samples, "recallpharma_http_request_duration_seconds_count", status="503") >= 1
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health").status_code == 200  # le processus vit : seule la base manque
