"""Circuit de validation de bout en bout sur PostgreSQL (CT-ING-01/02, CT-VAL-01 à CT-VAL-04).

Comptes du jeu A10 : A = cpt-06 (validateur), B = cpt-13 (validateur), C = cpt-07 (responsable réglementaire),
arbitre = cpt-15 (second responsable réglementaire), administrateur technique = cpt-10.
"""

from __future__ import annotations

import copy
import re
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.db

A, B, C, ARBITER, TECH = "cpt-06", "cpt-13", "cpt-07", "cpt-15", "cpt-10"
CRITICAL = [
    "denomination", "ma_number", "jurisdiction", "events", "holder", "components", "pharmaceutical_form",
    "routes", "target_species", "posology", "withdrawal_periods", "prohibitions", "contraindications",
    "dispensing_condition",
]  # fmt: skip


def as_user(user: str) -> dict[str, str]:
    return {"X-RecallPharma-User": user}


def upload(client: TestClient, content: bytes, title: str = "Décision d'AMM (SPÉCIMEN)", **extra: Any) -> Any:
    return client.post(
        "/v1/curation/documents",
        headers=as_user(A),
        files={"file": ("decision.pdf", content, "application/pdf")},
        data={"title": title, "nature": "officielle", "document_date": "2027-08-20", **extra},
    )


def new_payload() -> dict[str, Any]:
    return {
        "jurisdiction": "PA",
        "ma_number": "PA-V-2027-0100",
        "holder": "Laboratoires Alpha (fictif)",
        "manufacturer": "Beta Santé Animale (fictif)",
        "dispensing_condition": "sur ordonnance vétérinaire",
        "grant_date": "2027-08-15",
        "events": [{"type": "octroi", "decision_date": "2027-08-15", "effective_date": "2027-08-15"}],
        "product": {
            "name": "Produit-100",
            "designation": "florfénicol 300 mg/mL, solution injectable",
            "pharmaceutical_form": "solution injectable",
            "routes": ["IM"],
            "target_species": ["bovins"],
            "components": [
                {
                    "substance_id": "sub-10",
                    "strength_as_stated": "300 mg/mL",
                    "strength_value": "300",
                    "strength_unit": "mg",
                    "strength_basis": "par mL",
                }
            ],
        },
        "spc": {
            "languages": ["fr"],
            "posology": "20 mg/kg en IM, deux injections à 48 h d'intervalle",
            "contraindications": ["Ne pas utiliser chez les taureaux reproducteurs adultes."],
            "restrictions": [],
            "withdrawal_periods": [
                {
                    "species": "bovins",
                    "commodity": "viande et abats",
                    "route": "IM",
                    "kind": "valeur",
                    "value": "30",
                    "unit": "jour",
                },
                {"species": "bovins", "commodity": "lait", "route": "IM", "kind": "interdit"},
            ],
        },
    }


def blind_from(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "ma_number": payload["ma_number"],
        "components": [
            {"substance_id": x["substance_id"], "strength_as_stated": x["strength_as_stated"]}
            for x in payload["product"]["components"]
        ],
        "posology": payload["spc"]["posology"],
        "withdrawal_periods": payload["spc"]["withdrawal_periods"],
    }


def provenance(document_id: int) -> dict[str, Any]:
    return {
        f: {"document_id": document_id, "page": 1 if f in ("ma_number", "holder", "events") else 3} for f in CRITICAL
    }


def view_all(client: TestClient, proposal_id: int, user: str) -> None:
    for f in CRITICAL:
        r = client.post(f"/v1/curation/proposals/{proposal_id}/fields/{f}/source-view", headers=as_user(user))
        assert r.status_code == 200, r.json()


def first_validate(client: TestClient, proposal_id: int, user: str = B) -> Any:
    return client.post(
        f"/v1/curation/proposals/{proposal_id}/first-validation",
        headers=as_user(user),
        json={"approve": True, "confirmed_fields": CRITICAL},
    )


@pytest.fixture(scope="module")
def document_id(client: TestClient) -> int:
    r = upload(client, b"%PDF-1.7 decision fictive")
    assert r.status_code == 201
    return int(r.json()["id"])


def test_document_capture_ct_ing_01_02(client: TestClient, document_id: int) -> None:
    assert upload(client, b"%PDF-1.7 decision fictive").status_code == 409  # même empreinte
    v2 = upload(client, b"%PDF-1.7 decision fictive corrigee", replaces_document_id=str(document_id))
    assert v2.status_code == 201 and v2.json()["replaces_document_id"] == document_id
    tech = client.post(
        "/v1/curation/documents",
        headers=as_user(TECH),
        files={"file": ("x.pdf", b"autre", "application/pdf")},
        data={"title": "x", "nature": "officielle", "document_date": "2027-08-20"},
    )
    assert tech.status_code == 403


def test_source_document_is_served_to_circuit_roles_only(client: TestClient, document_id: int) -> None:
    r = client.get(f"/v1/curation/documents/{document_id}/file", headers=as_user(A))
    assert r.status_code == 200
    assert r.content == b"%PDF-1.7 decision fictive"
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert client.get(f"/v1/curation/documents/{document_id}/file", headers=as_user(TECH)).status_code == 403
    assert client.get(f"/v1/curation/documents/{document_id}/file", headers=as_user("cpt-03")).status_code == 403
    assert client.get("/v1/curation/documents/999999/file", headers=as_user(A)).status_code == 404


def test_new_authorisation_full_circuit_ct_val_01_02(client: TestClient, document_id: int) -> None:
    payload = new_payload()
    r = client.post("/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": {}})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert {i["code"] for i in r.json()["issues"]} == {"no_source"}

    assert client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A)).status_code == 422
    r = client.put(
        f"/v1/curation/proposals/{pid}",
        headers=as_user(A),
        json={"payload": payload, "provenance": provenance(document_id), "expected_revision": 1},
    )
    assert r.status_code == 200 and r.json()["issues"] == []
    stale = client.put(
        f"/v1/curation/proposals/{pid}",
        headers=as_user(A),
        json={"payload": payload, "provenance": provenance(document_id), "expected_revision": 1},
    )
    assert stale.status_code == 409
    assert (
        client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A)).json()["state"]
        == "en première validation"
    )

    # CT-VAL-01 : pas de confirmation sans avoir affiché la page source
    refused = first_validate(client, pid)
    assert refused.status_code == 422 and refused.json()["title"].startswith("Confirmation refusée")
    assert first_validate(client, pid, A).status_code == 403  # RG-32
    assert first_validate(client, pid, TECH).status_code == 403
    view_all(client, pid, B)
    assert first_validate(client, pid).json()["state"] == "en seconde validation"

    # Le second validateur ne voit pas les valeurs qu'il doit ressaisir
    form = client.get(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C)).json()
    assert form["payload"]["ma_number"] is None and form["payload"]["spc"]["withdrawal_periods"] is None
    assert client.get(f"/v1/curation/proposals/{pid}", headers=as_user(C)).json()["payload"]["ma_number"] is None

    blind = blind_from(payload)
    for user in (A, B):  # CT-VAL-02
        assert (
            client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(user), json=blind).status_code
            == 403
        )
    assert client.get("/v1/search", params={"q": "PA-V-2027-0100"}).json()["hits"] == []  # invisible avant C

    blind["ma_number"] = "pa-v-2027-0100"
    blind["components"][0]["strength_as_stated"] = "300 mg/ml"
    published = client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind).json()
    assert published["state"] == "publiée"
    ma_id = published["authorisation_id"]

    sheet = client.get(f"/v1/authorisations/{ma_id}").json()
    assert sheet["assessment"]["status"] == "valide"
    assert sheet["assessment"]["evidence"]["level"] == "A"
    assert sheet["regulation"]["validations"] == 2
    assert sheet["spc"]["posology"] == payload["spc"]["posology"]
    assert client.get("/v1/search", params={"q": "PA-V-2027-0100"}).json()["hits"][0]["authorisation_id"] == ma_id

    # CT-RCH-03 : chaque donnée cite son document et sa page ; le lien ouvre le document, avec date et niveau de preuve
    sources = {f["field"]: f for f in sheet["provenance"]}
    assert set(sources) == set(CRITICAL)
    wp = sources["withdrawal_periods"]
    assert (wp["document_id"], wp["page"], wp["file_available"]) == (document_id, 3, True)
    assert sources["ma_number"]["page"] == 1
    assert all(f["verified_at"] == sheet["regulation"]["last_verified_at"] for f in sheet["provenance"])
    assert all(f["evidence"]["level"] == "A" for f in sheet["provenance"])
    opened = client.get(f"/v1/documents/{document_id}/file")
    assert opened.status_code == 200 and opened.content.startswith(b"%PDF")
    assert opened.headers["content-disposition"].startswith("inline")

    # Le numéro est désormais pris : un doublon est refusé à la soumission (RG-01)
    dup = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()
    r = client.post(f"/v1/curation/proposals/{dup['id']}/submit", headers=as_user(A))
    assert r.status_code == 422 and "RG-01" in r.json()["title"]


def test_dispute_and_arbitration_ct_val_03_04(client: TestClient, document_id: int) -> None:
    r = client.post("/v1/curation/authorisations/amm-001/proposals", headers=as_user(A))
    assert r.status_code == 201
    proposal = r.json()
    pid = proposal["id"]
    payload = copy.deepcopy(proposal["payload"])
    payload["spc"]["posology"] = "10 mg/kg en IM pendant 3 jours"
    original = payload["spc"]["withdrawal_periods"][0]["value"]
    payload["spc"]["withdrawal_periods"][0]["value"] = "35"
    r = client.put(
        f"/v1/curation/proposals/{pid}",
        headers=as_user(A),
        json={"payload": payload, "provenance": provenance(document_id), "expected_revision": proposal["revision"]},
    )
    assert r.status_code == 200
    assert client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A)).status_code == 200

    history = client.get(f"/v1/curation/proposals/{pid}/history", headers=as_user(A)).json()
    corrections = {c["field"] for c in history[1]["detail"]["corrections"]}  # CT-VAL-04
    assert {"posology", "withdrawal_periods"} <= corrections

    view_all(client, pid, B)
    assert first_validate(client, pid).status_code == 200

    blind = blind_from(payload)
    blind["withdrawal_periods"][0]["value"] = original  # C lit l'ancienne valeur : désaccord
    disputed = client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind).json()
    assert disputed["state"] == "en litige"
    assert [d["field"] for d in disputed["discrepancies"]] == ["withdrawal_periods"]

    # RG-11 : la version publiée reste visible, « en cours de vérification »
    sheet = client.get("/v1/authorisations/amm-001").json()
    assert any(b["rule"] == "RG-11" for b in sheet["assessment"]["banners"])
    assert sheet["spc"]["withdrawal_periods"][0]["value"] == original

    arbitration = {"decision": "retenir la ressaisie", "reason": "RCP p. 3 : délai de 28 jours pour la viande"}
    assert (
        client.post(f"/v1/curation/proposals/{pid}/arbitration", headers=as_user(C), json=arbitration).status_code
        == 403
    )
    assert (
        client.post(
            f"/v1/curation/proposals/{pid}/arbitration", headers=as_user(ARBITER), json={**arbitration, "reason": ""}
        ).status_code
        == 422
    )
    done = client.post(f"/v1/curation/proposals/{pid}/arbitration", headers=as_user(ARBITER), json=arbitration).json()
    assert done["state"] == "publiée" and done["arbitration_reason"] == arbitration["reason"]

    sheet = client.get("/v1/authorisations/amm-001").json()
    assert not any(b["rule"] == "RG-11" for b in sheet["assessment"]["banners"])
    assert float(sheet["spc"]["withdrawal_periods"][0]["value"]) == float(original)
    assert sheet["spc"]["version_label"] == "v2"  # l'ancien RCP reste en base (v1)
    last = client.get(f"/v1/curation/proposals/{pid}/history", headers=as_user(A)).json()[-1]
    assert last["action"] == "arbitrage" and last["detail"]["reason"] == arbitration["reason"]


def test_source_dispute_then_validator_dispute_ct_val_03(client: TestClient, document_id: int) -> None:
    """EXF-VAL-03 : discordance entre sources (signalée par B), puis entre validateurs (ressaisie de C)."""
    listing = upload(client, b"%PDF-1.7 liste officielle fictive", title="Liste des AMM (SPÉCIMEN)").json()["id"]
    payload = new_payload()
    payload["ma_number"] = "PA-V-2027-0500"
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    view_all(client, pid, B)

    def dispute(**patch: Any) -> Any:
        body = {
            "field": "withdrawal_periods",
            "document_id": listing,
            "page": 2,
            "value": "viande et abats : 35 jours",
            "reason": "La liste officielle indique 35 jours, le RCP cité 30 jours",
        }
        return client.post(f"/v1/curation/proposals/{pid}/source-dispute", headers=as_user(B), json=body | patch)

    assert dispute(document_id=document_id, page=3).json()["type"].endswith("/same_source")
    disputed = dispute().json()
    assert disputed["state"] == "en litige" and disputed["first_validator"] == B
    [d] = disputed["discrepancies"]
    assert (d["kind"], d["entered"], d["source"]) == (
        "sources",
        "viande et abats : 35 jours",
        {"document_id": listing, "page": 2},
    )
    assert d["cited"] == {"document_id": document_id, "page": 3} and d["prepared"][0]["value"] == "30"

    def arbitrate(user: str, decision: str, reason: str) -> Any:
        return client.post(
            f"/v1/curation/proposals/{pid}/arbitration",
            headers=as_user(user),
            json={"decision": decision, "reason": reason},
        )

    assert arbitrate(B, "retenir la préparation", "je maintiens").status_code == 403  # B a ouvert le litige
    assert arbitrate(ARBITER, "retenir la ressaisie", "sans objet").json()["type"].endswith("/no_blind_entry")
    # La source citée l'emporte : le double contrôle reprend à la première validation.
    resumed = arbitrate(ARBITER, "retenir la préparation", "Le RCP du 20 août est la décision en vigueur").json()
    assert resumed["state"] == "en première validation"
    assert resumed["first_validator"] is None and resumed["discrepancies"] is None
    assert first_validate(client, pid).json()["state"] == "en seconde validation"

    blind = blind_from(payload)
    blind["withdrawal_periods"][0]["value"] = "35"  # C lit la liste, pas le RCP
    assert (
        client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind).json()["state"]
        == "en litige"
    )
    reason = "Vérifié auprès de l'autorité : la liste du 1er septembre remplace le RCP, 35 jours"
    returned = arbitrate(ARBITER, "renvoyer au préparateur", reason).json()
    assert returned["state"] == "proposée" and returned["second_validator"] is None

    # A corrige valeur et citation ; le circuit complet publie la valeur retenue.
    payload["spc"]["withdrawal_periods"][0]["value"] = "35"
    cited = provenance(document_id) | {"withdrawal_periods": {"document_id": listing, "page": 2}}
    r = client.put(
        f"/v1/curation/proposals/{pid}",
        headers=as_user(A),
        json={"payload": payload, "provenance": cited, "expected_revision": returned["revision"]},
    )
    assert r.status_code == 200, r.text
    client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    view_all(client, pid, B)
    first_validate(client, pid)
    published = client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind).json()
    assert published["state"] == "publiée"
    sheet = client.get(f"/v1/authorisations/{published['authorisation_id']}").json()
    assert float(sheet["spc"]["withdrawal_periods"][0]["value"]) == 35
    assert {f["field"]: f["document_id"] for f in sheet["provenance"]}["withdrawal_periods"] == listing

    # Chaque arbitrage figure au journal avec son motif.
    steps = client.get(f"/v1/curation/proposals/{pid}/history", headers=as_user(A)).json()
    assert [s["action"] for s in steps if s["action"] in ("discordance entre sources", "arbitrage")] == [
        "discordance entre sources",
        "arbitrage",
        "arbitrage",
    ]
    audit = client.get(
        "/v1/admin/audit", headers=as_user("cpt-11"), params={"object_type": "proposal", "object_id": str(pid)}
    ).json()["events"]
    assert reason in [e["reason"] for e in audit if e["action"] == "proposition:arbitrage"]


def test_edit_after_signature_resets_review(client: TestClient, document_id: int) -> None:
    payload = new_payload()
    payload["ma_number"] = "PA-V-2027-0200"
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    view_all(client, pid, B)
    assert first_validate(client, pid).json()["first_validator"] == B
    payload["holder"] = "Gamma Vet (fictif)"
    r = client.put(
        f"/v1/curation/proposals/{pid}",
        headers=as_user(A),
        json={"payload": payload, "provenance": provenance(document_id), "expected_revision": 1},
    ).json()
    assert r["state"] == "proposée" and r["first_validator"] is None
    client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    refused = first_validate(client, pid)  # pages vues à la révision précédente : à revoir
    assert refused.status_code == 422


def test_ambiguous_strength_cannot_be_submitted_rg_07(client: TestClient, document_id: int) -> None:
    payload = new_payload()
    payload["ma_number"] = "PA-V-2027-0300"
    payload["product"]["components"][0] |= {
        "strength_as_stated": "10 %",
        "strength_value": None,
        "strength_unit": None,
        "strength_basis": None,
    }
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    r = client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    assert r.status_code == 422 and "sans base déclarée" in r.json()["title"]


def test_spc_sections_extracted_from_pdf_are_validated_then_published_and_indexed(client: TestClient) -> None:
    from tests.domain.test_spc_extraction import PAGE_1, PAGE_2, PAGE_3
    from tests.pdf_fixture import make_pdf

    doc = upload(client, make_pdf([PAGE_1, PAGE_2, PAGE_3]), title="RCP Produit-400 (SPÉCIMEN)").json()["id"]
    assert client.post(f"/v1/curation/documents/{doc}/spc-extraction", headers=as_user(TECH)).status_code == 403
    r = client.post(f"/v1/curation/documents/{doc}/spc-extraction", headers=as_user(A))
    assert r.status_code == 200, r.text
    extraction = r.json()
    assert extraction["page_count"] == 3
    assert [x["rubric"] for x in extraction["sections"]] == [
        "1",
        "2",
        "3.1",
        "3.2",
        "3.3",
        "3.4",
        "3.9",
        "3.12",
        "6",
        "7",
    ]
    assert extraction["missing"] == ["3.5", "3.11"]
    withdrawal = next(x for x in extraction["sections"] if x["rubric"] == "3.12")
    assert withdrawal["page"] == 2 and withdrawal["text"].startswith("Viande et abats : 30 jours.")

    # Le préparateur relit, corrige au besoin, et joint les rubriques à la proposition.
    payload = new_payload()
    payload["ma_number"] = "PA-V-2027-0400"
    payload["product"]["name"] = "Produit-400"
    payload["spc"]["sections"] = [
        {k: x[k] for k in ("rubric", "language", "text", "page", "document_id")} for x in extraction["sections"]
    ]
    bad = copy.deepcopy(payload)
    bad["spc"]["sections"][0]["rubric"] = "9.9"
    assert (
        client.post(
            "/v1/curation/proposals", headers=as_user(A), json={"payload": bad, "provenance": provenance(doc)}
        ).status_code
        == 422
    )
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(doc)}
    ).json()["id"]
    client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
    view_all(client, pid, B)
    assert first_validate(client, pid).json()["state"] == "en seconde validation"
    form = client.get(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C)).json()
    assert form["payload"]["spc"]["sections"] is None  # le texte révélerait posologie et temps d'attente
    published = client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind_from(payload))
    ma_id = published.json()["authorisation_id"]

    sections = client.get(f"/v1/authorisations/{ma_id}/spc/sections").json()
    assert len(sections) == 10
    published_12 = next(x for x in sections if x["rubric"] == "3.12")
    assert published_12["page"] == 2 and published_12["source_title"] == "RCP Produit-400 (SPÉCIMEN)"
    found = client.get(
        "/v1/spc-passages", params={"q": "taureaux reproduction", "jurisdiction": "PA", "ma_ids": ma_id}
    ).json()
    assert found["mode"] == "hybride" and any("taureaux" in h["text"] for h in found["passages"])


def test_spc_extraction_rejects_non_pdf_and_scans(client: TestClient) -> None:
    from tests.pdf_fixture import make_pdf

    not_pdf = upload(client, b"ceci n'est pas un PDF", title="Note").json()["id"]
    r = client.post(f"/v1/curation/documents/{not_pdf}/spc-extraction", headers=as_user(A))
    assert r.status_code == 422 and r.json()["type"].endswith("/unreadable_pdf")
    scan = upload(client, make_pdf(["", ""]), title="Scan").json()["id"]
    r = client.post(f"/v1/curation/documents/{scan}/spc-extraction", headers=as_user(A))
    assert r.status_code == 422 and "scanné" in r.json()["title"]


def test_audit_chain_intact_after_workflow(client: TestClient) -> None:
    from recallpharma.db.audit import verify_chain
    from recallpharma.db.session import session_factory

    with session_factory()() as session:
        assert verify_chain(session) is None


def test_only_documents_cited_by_a_published_sheet_are_public_ct_rch_03(client: TestClient) -> None:
    uncited = upload(client, b"%PDF-1.7 brouillon non cite", title="Brouillon interne").json()["id"]
    assert client.get(f"/v1/documents/{uncited}/file").status_code == 404
    assert client.get("/v1/documents/999999/file").status_code == 404
    seed = client.get("/v1/authorisations/amm-003").json()["provenance"]
    assert {f["title"] for f in seed} == {seed[0]["title"]} and seed[0]["title"]  # source unique de la fiche
    assert all(f["page"] is None and f["file_available"] is False for f in seed)  # jeu A10 : listes sans fichier


def publish_through_circuit(client: TestClient, pid: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Soumission par A, première validation par B, ressaisie à l'aveugle concordante par C."""
    assert client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A)).status_code == 200
    view_all(client, pid, B)
    assert first_validate(client, pid).status_code == 200
    r = client.post(f"/v1/curation/proposals/{pid}/blind-entry", headers=as_user(C), json=blind_from(payload))
    assert r.json()["state"] == "publiée", r.text
    return dict(r.json())


def test_holder_change_keeps_the_former_holder_for_earlier_dates_ct_ref_07(
    client: TestClient, document_id: int
) -> None:
    payload = {**new_payload(), "ma_number": "PA-V-2027-0107"}
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    ma_id = publish_through_circuit(client, pid, payload)["authorisation_id"]

    # Transfert de titulaire, effectif au 1er septembre, publié le 7 (date de référence).
    update = client.post(f"/v1/curation/authorisations/{ma_id}/proposals", headers=as_user(A)).json()
    changed = {
        **update["payload"],
        "holder": "Gamma Vétérinaire (fictif)",
        "manufacturer": "Delta Pharma (fictif)",
        "effective_from": "2027-09-01",
    }
    r = client.put(
        f"/v1/curation/proposals/{update['id']}",
        headers=as_user(A),
        json={"payload": changed, "provenance": provenance(document_id), "expected_revision": update["revision"]},
    )
    assert r.status_code == 200, r.text
    publish_through_circuit(client, update["id"], changed)

    def sheet(**params: str) -> dict[str, Any]:
        return dict(client.get(f"/v1/authorisations/{ma_id}", params=params).json())

    assert sheet()["regulation"]["holder"] == "Gamma Vétérinaire (fictif)"
    assert sheet(as_of="2027-09-01")["regulation"]["holder"] == "Gamma Vétérinaire (fictif)"
    before = sheet(as_of="2027-08-31")
    assert before["regulation"]["holder"] == "Laboratoires Alpha (fictif)"  # l'ancienne valeur est restituée
    assert before["regulation"]["manufacturer"] == "Beta Santé Animale (fictif)"
    assert before["assessment"]["status"] == "valide"

    # Les deux valeurs figurent à l'historique, avec la date d'effet ; seuls les champs modifiés y sont.
    history = {h["field"]: h for h in sheet()["history"]}
    assert set(history) == {"holder", "manufacturer"}
    assert (history["holder"]["before"], history["holder"]["after"]) == (
        "Laboratoires Alpha (fictif)",
        "Gamma Vétérinaire (fictif)",
    )
    assert history["holder"]["valid_from"] == "2027-09-01" and history["holder"]["label"] == "Titulaire"
    # Le registre de recherche montre la valeur actuelle.
    hit = client.get("/v1/search", params={"q": "PA-V-2027-0107"}).json()["hits"][0]
    assert hit["authorisation_id"] == ma_id


def test_duplicate_is_refused_and_the_public_id_of_the_first_is_stable_ct_ref_04(
    client: TestClient, document_id: int
) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from recallpharma.db.session import get_engine

    payload = {**new_payload(), "ma_number": "PA-V-2027-0104"}

    def propose(data: dict[str, Any]) -> int:
        r = client.post(
            "/v1/curation/proposals", headers=as_user(A), json={"payload": data, "provenance": provenance(document_id)}
        )
        return int(r.json()["id"])

    ma_id = publish_through_circuit(client, propose(payload), payload)["authorisation_id"]
    sheet = client.get(f"/v1/authorisations/{ma_id}").json()
    public_id = sheet["public_id"]
    # EXD-02 : identifiant lisible, préfixé de la juridiction, distinct de ceux du jeu A10.
    assert re.fullmatch(r"RP-PA-\d{6}", public_id) and int(public_id[-6:]) > 60
    assert client.get(f"/v1/authorisations/{public_id}").json()["authorisation_id"] == ma_id
    hit = client.get("/v1/search", params={"q": "PA-V-2027-0104"}).json()["hits"][0]
    assert hit["public_id"] == public_id

    # Même juridiction, même numéro, écrit autrement : refusé à la soumission (RG-01).
    dup = propose({**payload, "ma_number": "pa v 2027 0104"})
    r = client.post(f"/v1/curation/proposals/{dup}/submit", headers=as_user(A))
    assert r.status_code == 422 and "RG-01" in r.json()["title"]
    # Le même numéro dans une autre juridiction n'est pas un doublon.
    elsewhere = propose({**payload, "jurisdiction": "PB"})
    assert client.post(f"/v1/curation/proposals/{elsewhere}/submit", headers=as_user(A)).status_code == 200

    # Une mise à jour publiée garde l'identifiant public.
    update = client.post(f"/v1/curation/authorisations/{ma_id}/proposals", headers=as_user(A)).json()
    changed = {**update["payload"], "holder": "Gamma Vétérinaire (fictif)"}
    r = client.put(
        f"/v1/curation/proposals/{update['id']}",
        headers=as_user(A),
        json={"payload": changed, "provenance": provenance(document_id), "expected_revision": update["revision"]},
    )
    assert r.status_code == 200, r.text
    assert publish_through_circuit(client, update["id"], changed)["authorisation_id"] == ma_id
    after = client.get(f"/v1/authorisations/{public_id}").json()
    assert after["public_id"] == public_id and after["regulation"]["holder"] == "Gamma Vétérinaire (fictif)"

    # La base garantit les deux règles, quel que soit le chemin d'écriture.
    with get_engine().connect() as conn, pytest.raises(DBAPIError, match="non modifiable"):
        conn.execute(text("UPDATE reg.authorisation SET public_id = 'RP-PA-999999' WHERE id = :id"), {"id": ma_id})
    with get_engine().connect() as conn, pytest.raises(DBAPIError, match="jurisdiction_number"):
        conn.execute(
            text(
                "INSERT INTO reg.authorisation (id, jurisdiction_code, ma_number, ma_number_normalized, product_id,"
                " procedure, holder, grant_date, last_verified_at)"
                " SELECT 'amm-doublon', jurisdiction_code, ma_number, ma_number_normalized, product_id, procedure,"
                " holder, grant_date, last_verified_at FROM reg.authorisation WHERE id = :id"
            ),
            {"id": ma_id},
        )


def test_spc_keeps_zero_prohibited_and_value_apart_and_old_versions_stay_viewable_ct_ref_05(
    client: TestClient, document_id: int
) -> None:
    base = new_payload()
    meat = {"species": "bovins", "commodity": "viande et abats", "route": "IM", "kind": "valeur", "unit": "jour"}
    periods = [
        {**meat, "value": "28"},
        {"species": "bovins", "commodity": "lait", "route": "IM", "kind": "valeur", "value": "0", "unit": "jour"},
        {"species": "ovins", "commodity": "lait", "route": "IM", "kind": "interdit"},
    ]
    payload = {
        **base,
        "ma_number": "PA-V-2027-0105",
        "product": {**base["product"], "target_species": ["bovins", "ovins"]},
        "spc": {**base["spc"], "withdrawal_periods": periods},
    }
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    ma_id = publish_through_circuit(client, pid, payload)["authorisation_id"]

    def new_version(value: str, effective_from: str) -> None:
        update = client.post(f"/v1/curation/authorisations/{ma_id}/proposals", headers=as_user(A)).json()
        spc = {**update["payload"]["spc"], "withdrawal_periods": [{**meat, "value": value}, *periods[1:]]}
        changed = {**update["payload"], "spc": spc, "effective_from": effective_from}
        r = client.put(
            f"/v1/curation/proposals/{update['id']}",
            headers=as_user(A),
            json={"payload": changed, "provenance": provenance(document_id), "expected_revision": update["revision"]},
        )
        assert r.status_code == 200, r.text
        publish_through_circuit(client, update["id"], changed)

    def sheet(**params: str) -> dict[str, Any]:
        return dict(client.get(f"/v1/authorisations/{ma_id}", params=params).json())

    def shown(**params: str) -> tuple[str, list[tuple[str, str, str, str | None]]]:
        spc = sheet(**params)["spc"]
        return spc["version_label"], [
            (w["species"], w["commodity"], w["kind"], w["value"] and str(float(w["value"])))
            for w in spc["withdrawal_periods"]
        ]

    # RG-08 : 28 jours, zéro jour et usage interdit restent trois situations distinctes.
    assert shown() == (
        "v1",
        [
            ("bovins", "viande et abats", "valeur", "28.0"),
            ("bovins", "lait", "valeur", "0.0"),
            ("ovins", "lait", "interdit", None),
        ],
    )
    end = f"/v1/authorisations/{ma_id}/withdrawal-end"
    body = {"route": "IM", "last_administration": "2027-09-07T14:30:00+01:00"}
    outcomes = {
        (sp, c): client.post(end, json={**body, "species": sp, "commodity": c}).json()["outcome"]
        for sp, c in (("bovins", "viande et abats"), ("bovins", "lait"), ("ovins", "lait"))
    }
    assert outcomes == {
        ("bovins", "viande et abats"): "calculé",
        ("bovins", "lait"): "aucun temps d'attente",
        ("ovins", "lait"): "usage interdit",
    }

    # Nouvelle version, effective au 1er septembre, publiée le 7 : l'ancienne reste consultable à une date antérieure.
    new_version("35", "2027-09-01")
    assert shown()[0] == "v2" and shown()[1][0][3] == "35.0"
    before = shown(as_of="2027-08-31")
    assert before[0] == "v1" and before[1][0][3] == "28.0" and before[1][1:] == shown()[1][1:]

    # Version datée plus tard : annoncée, mais la fiche et le calcul d'aujourd'hui gardent la version en vigueur.
    new_version("42", "2027-12-01")
    refs = [(v["version_label"], v["valid_from"], v["shown"]) for v in sheet()["spc_versions"]]
    assert refs == [("v1", "2027-08-15", False), ("v2", "2027-09-01", True), ("v3", "2027-12-01", False)]
    assert shown()[0] == "v2" and shown(as_of="2027-12-01")[1][0][3] == "42.0"
    meat_end = client.post(end, json={**body, "species": "bovins", "commodity": "viande et abats"}).json()
    assert meat_end["period"]["value"] in ("35", "35.000") and meat_end["earliest"].startswith("2027-10-13")


def test_suspension_and_lift_open_and_close_an_alert_and_expiry_raises_a_task_ct_ref_08(
    client: TestClient, document_id: int
) -> None:
    def publish_new(number: str, **extra: Any) -> str:
        payload = {**new_payload(), "ma_number": number, **extra}
        pid = client.post(
            "/v1/curation/proposals",
            headers=as_user(A),
            json={"payload": payload, "provenance": provenance(document_id)},
        ).json()["id"]
        return str(publish_through_circuit(client, pid, payload)["authorisation_id"])

    def add_event(ma_id: str, event: dict[str, str]) -> None:
        update = client.post(f"/v1/curation/authorisations/{ma_id}/proposals", headers=as_user(A)).json()
        changed = {**update["payload"], "events": [*update["payload"]["events"], event]}
        r = client.put(
            f"/v1/curation/proposals/{update['id']}",
            headers=as_user(A),
            json={"payload": changed, "provenance": provenance(document_id), "expected_revision": update["revision"]},
        )
        assert r.status_code == 200, r.text
        publish_through_circuit(client, update["id"], changed)

    def sheet(ma_id: str, **params: str) -> dict[str, Any]:
        return dict(client.get(f"/v1/authorisations/{ma_id}", params=params).json())

    # Suspension publiée sur une AMM valide : statut, bandeau rouge, alerte créée et diffusée.
    ma_id = publish_new("PA-V-2027-0108")
    assert sheet(ma_id)["assessment"]["status"] == "valide" and sheet(ma_id)["alerts"] == []
    suspension = {
        "type": "suspension",
        "decision_date": "2027-09-01",
        "effective_date": "2027-09-02",
        "end_date": "2027-12-01",
        "reason": "Défaut de qualité (fictif)",
    }
    add_event(ma_id, suspension)
    suspended = sheet(ma_id)
    assert suspended["assessment"]["status"] == "suspendue"
    assert next((b["rule"], b["level"]) for b in suspended["assessment"]["banners"]) == ("RG-15", "rouge")
    [alert] = suspended["alerts"]
    assert (alert["type"], alert["level"], alert["published_at"], alert["closed_at"]) == (
        "suspension d'AMM",
        "rouge",
        "2027-09-02",
        None,
    )
    assert "PA-V-2027-0108" in alert["text"] and "Défaut de qualité" in alert["text"]
    assert alert["id"] in {a["id"] for a in client.get("/v1/alerts", params={"jurisdiction": "PA"}).json()}
    assert sheet(ma_id, as_of="2027-09-01")["alerts"] == []  # pas encore publiée la veille de l'effet

    # Levée : « valide » rétabli, alerte close à la date de la levée ; la période suspendue reste lisible.
    add_event(ma_id, {"type": "levée de suspension", "decision_date": "2027-09-05", "effective_date": "2027-09-05"})
    lifted = sheet(ma_id)
    assert lifted["assessment"]["status"] == "valide"
    assert [a["closed_at"] for a in lifted["alerts"]] == ["2027-09-05"]
    assert sheet(ma_id, as_of="2027-09-03")["assessment"]["status"] == "suspendue"

    # Expiration sans renouvellement : valide la veille et le jour, « expirée, à confirmer » le lendemain, avec tâche.
    expiring = publish_new("PA-V-2027-0118", expiry_date="2027-09-07")
    statuses = [sheet(expiring, as_of=d)["assessment"]["status"] for d in ("2027-09-06", "2027-09-07", "2027-09-08")]
    assert statuses == ["valide", "valide", "expirée, à confirmer"]

    def tasks(as_of: str) -> dict[str, dict[str, Any]]:
        r = client.get("/v1/curation/verification-tasks", headers=as_user(A), params={"as_of": as_of})
        return {t["authorisation_id"]: t for t in r.json()}

    assert expiring not in tasks("2027-09-07")
    task = tasks("2027-09-08")[expiring]
    assert (task["reason"], task["since"], task["proposal_id"]) == ("échéance dépassée", "2027-09-08", None)
    assert ma_id not in tasks("2027-12-15")  # levée : pas de tâche à l'échéance de la suspension
    update = client.post(f"/v1/curation/authorisations/{expiring}/proposals", headers=as_user(A)).json()
    assert tasks("2027-09-08")[expiring]["proposal_id"] == update["id"]  # prise en charge, visible dans la liste


def test_reverification_thresholds_lower_the_evidence_and_raise_a_task_ct_val_05(
    client: TestClient, document_id: int
) -> None:
    payload = {**new_payload(), "ma_number": "PA-V-2027-0505"}
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    ma_id = publish_through_circuit(client, pid, payload)["authorisation_id"]
    verified = date.fromisoformat(client.get(f"/v1/authorisations/{ma_id}").json()["regulation"]["last_verified_at"])

    def at(days: int) -> tuple[str, list[str], str | None]:
        day = (verified + timedelta(days=days)).isoformat()
        a = client.get(f"/v1/authorisations/{ma_id}", params={"as_of": day}).json()["assessment"]
        tasks = client.get("/v1/curation/verification-tasks", headers=as_user(A), params={"as_of": day}).json()
        task = next((t["reason"] for t in tasks if t["authorisation_id"] == ma_id), None)
        return a["evidence"]["level"], a["mentions"], task

    assert at(180) == ("A", [], None)
    assert at(181) == ("B", ["à revérifier"], "revérification due")
    assert at(365)[:2] == ("B", ["à revérifier"])
    lapsed = (verified + timedelta(days=365)).isoformat()
    assert at(366) == ("D", [f"vérification échue depuis le {lapsed}"], "revérification due")


def test_community_authorisation_is_valid_in_each_member_state_and_nowhere_else_ct_ref_06(
    client: TestClient, document_id: int
) -> None:
    number = "CC-V-2027-0106"
    community = {**new_payload(), "jurisdiction": "CC", "ma_number": number}

    # Procédure et juridiction doivent concorder (RG-05) : refus à la soumission, dans les deux sens.
    for payload in ({**community, "procedure": "nationale"}, {**new_payload(), "procedure": "communautaire"}):
        pid = client.post(
            "/v1/curation/proposals",
            headers=as_user(A),
            json={"payload": payload, "provenance": provenance(document_id)},
        ).json()["id"]
        refused = client.post(f"/v1/curation/proposals/{pid}/submit", headers=as_user(A))
        assert refused.status_code == 422 and "RG-05" in refused.json()["title"]

    payload = {**community, "procedure": "communautaire"}
    pid = client.post(
        "/v1/curation/proposals", headers=as_user(A), json={"payload": payload, "provenance": provenance(document_id)}
    ).json()["id"]
    ma_id = publish_through_circuit(client, pid, payload)["authorisation_id"]

    sheet = client.get(f"/v1/authorisations/{ma_id}").json()
    assert sheet["jurisdiction"]["code"] == "CC" and sheet["regulation"]["procedure"] == "communautaire"
    assert [j["code"] for j in sheet["valid_in"]] == ["C1", "C2"]
    assert sheet["assessment"]["status"] == "valide"

    known = [j["code"] for j in client.get("/v1/jurisdictions").json()]
    assert set(known) == {"PA", "PB", "CC", "C1", "C2"}
    for code in known:
        found = client.get("/v1/search", params={"q": number, "jurisdiction": code}).json()
        hit = next(h for h in found["hits"] if h["authorisation_id"] == ma_id)
        valid_here = code in ("C1", "C2", "CC")
        assert hit["applies_to_requested"] is valid_here, code
        assert (found["notice"] is None) is valid_here, code  # RG-16 ailleurs : « non vérifié comme autorisé »
        only = client.get("/v1/search", params={"q": number, "jurisdiction": code, "applicable_only": "true"}).json()
        assert any(h["authorisation_id"] == ma_id for h in only["hits"]) is valid_here, code
