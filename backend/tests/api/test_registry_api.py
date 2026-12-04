"""Tests de l'API sur une vraie base PostgreSQL chargée avec le jeu A10 (CT-REG-01, CT-REG-02, CT-ALR-03)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.db

AS_OF = {"as_of": "2027-09-07"}


def test_search_tolerates_accents_and_typos(client: TestClient) -> None:
    exact = client.get("/v1/search", params={"q": "oxytétracycline", **AS_OF}).json()
    assert exact["hits"]
    no_accent = client.get("/v1/search", params={"q": "oxytetracycline", **AS_OF}).json()
    assert {h["authorisation_id"] for h in no_accent["hits"]} == {h["authorisation_id"] for h in exact["hits"]}
    typo = client.get("/v1/search", params={"q": "oxytetracyline", **AS_OF}).json()
    assert typo["hits"]


def test_search_by_ma_number(client: TestClient) -> None:
    hits = client.get("/v1/search", params={"q": "pa v 2023 0002", **AS_OF}).json()["hits"]
    assert hits[0]["authorisation_id"] == "amm-002"


def test_categories_count_and_filter_search(client: TestClient) -> None:
    categories = {c["code"]: c for c in client.get("/v1/categories").json()}
    assert categories["antibiotiques"]["count"] > 0
    res = client.get("/v1/search", params={"category": "endectocides", **AS_OF}).json()
    assert res["category"] == "endectocides"
    assert len(res["hits"]) == min(categories["endectocides"]["count"], 25)
    assert all("ivermectine" in h["substances"] for h in res["hits"])
    both = client.get("/v1/search", params={"q": "ivermectine", "category": "antibiotiques", **AS_OF}).json()
    assert both["hits"] == []
    assert client.get("/v1/search", params=AS_OF).status_code == 422
    assert client.get("/v1/search", params={"category": "inconnue", **AS_OF}).status_code == 422


def test_filters_match_the_reference_query_ct_rch_02(client: TestClient) -> None:
    """Pays A, bovins, forme injectable, AMM valide : même liste que la requête de référence, fiche par fiche."""
    filters = {"jurisdiction": "PA", "applicable_only": "true", "species": "bovins", "form": "injectable"}
    res = client.get("/v1/search", params={**filters, "status": "valide", "limit": "100", **AS_OF}).json()
    published = client.get(
        "/v1/admin/authorisations", headers={"X-RecallPharma-User": "cpt-11"}, params={"state": "publiée"}
    ).json()
    reference = set()
    for row in published:
        sheet = client.get(f"/v1/authorisations/{row['id']}", params=AS_OF).json()
        juris, identity = sheet["jurisdiction"], sheet["identity"]
        if (
            "PA" in (juris["code"], *juris["members"])
            and "bovins" in identity["target_species"]
            and "injectable" in identity["pharmaceutical_form"]
            and sheet["assessment"]["status"] == "valide"
        ):
            reference.add(row["id"])
    assert reference and len(reference) < len(published)
    ids = [h["authorisation_id"] for h in res["hits"]]
    assert set(ids) == reference and len(ids) == len(reference)
    assert res["notice"] is None and all(h["applies_to_requested"] for h in res["hits"])
    assert (res["species"], res["form"], res["status"], res["applicable_only"]) == (
        "bovins",
        "injectable",
        "valide",
        True,
    )

    # Sans le filtre de statut, les AMM suspendues ou retirées reviennent, avec leur statut affiché.
    wider = client.get("/v1/search", params={**filters, "limit": "100", **AS_OF}).json()["hits"]
    assert reference < {h["authorisation_id"] for h in wider}
    assert {h["assessment"]["status"] for h in wider} - {"valide"}


def test_filter_values_and_validation(client: TestClient) -> None:
    f = client.get("/v1/search/filters").json()
    assert "bovins" in f["species"] and "valide" in f["statuses"]
    assert [x["code"] for x in f["forms"]][:2] == ["injectable", "buvable"]
    assert client.get("/v1/search", params={"form": "gelule", **AS_OF}).status_code == 422
    assert client.get("/v1/search", params={"status": "active", **AS_OF}).status_code == 422
    assert client.get("/v1/search", params={"species": "bovins", "applicable_only": "true"}).status_code == 422
    dogs = client.get("/v1/search", params={"species": "chiens", "q": "produit", **AS_OF}).json()["hits"]
    assert dogs and all(
        "chiens"
        in client.get(f"/v1/authorisations/{h['authorisation_id']}", params=AS_OF).json()["identity"]["target_species"]
        for h in dogs
    )


def test_unpublished_never_visible(client: TestClient) -> None:
    assert client.get("/v1/authorisations/amm-024", params=AS_OF).status_code == 404
    hits = client.get("/v1/search", params={"q": "albendazole", **AS_OF}).json()["hits"]
    assert "amm-024" not in {h["authorisation_id"] for h in hits}


def test_suspended_red_banner_ct_reg_01(client: TestClient) -> None:
    sheet = client.get("/v1/authorisations/amm-002", params=AS_OF).json()
    assert sheet["assessment"]["status"] == "suspendue"
    assert sheet["assessment"]["banners"][0]["level"] == "rouge"
    assert "Ne pas délivrer" in sheet["assessment"]["banners"][0]["text"]
    assert any(a["id"] == "alr-001" for a in sheet["alerts"])


def test_bitemporal_sheet(client: TestClient) -> None:
    before = client.get("/v1/authorisations/amm-002", params={"as_of": "2027-07-01"}).json()
    assert before["assessment"]["status"] == "valide"


def test_foreign_authorisation_rg_16_ct_reg_02(client: TestClient) -> None:
    pa_only = client.get("/v1/search", params={"q": "PA-V-2023-0001", **AS_OF}).json()
    assert pa_only["hits"][0]["jurisdiction"] == "PA"
    res = client.get("/v1/search", params={"q": "PA-V-2023-0001", "jurisdiction": "PB", **AS_OF}).json()
    assert res["hits"] and not res["hits"][0]["applies_to_requested"]
    assert res["notice"].startswith("Non vérifié comme autorisé dans cette juridiction")


def test_community_authorisation_applies_to_members(client: TestClient) -> None:
    sheet = client.get("/v1/authorisations/amm-049", params=AS_OF).json()
    number = sheet["regulation"]["ma_number"]
    res = client.get("/v1/search", params={"q": number, "jurisdiction": "C1", **AS_OF}).json()
    assert res["hits"][0]["applies_to_requested"] and res["notice"] is None


def test_withdrawal_end_and_ambiguity(client: TestClient) -> None:
    body = {
        "species": "bovins",
        "commodity": "viande et abats",
        "last_administration": "2027-09-07T14:30:00+01:00",
    }
    ambiguous = client.post("/v1/authorisations/amm-002/withdrawal-end", json=body)
    assert ambiguous.status_code == 409
    assert ambiguous.headers["content-type"].startswith("application/problem+json")
    assert len(ambiguous.json()["candidates"]) == 2
    ok = client.post("/v1/authorisations/amm-002/withdrawal-end", json={**body, "route": "IM"}).json()
    assert ok["earliest"].startswith("2027-09-22T00:00:00")  # 14 j → 21/09 14:30 → début du 22
    assert "arrondi au début du jour suivant" in ok["formula"]
    off_label = client.post("/v1/authorisations/amm-002/withdrawal-end", json={**body, "species": "chevaux"})
    assert off_label.status_code == 422 and "Hors AMM" in off_label.json()["title"]
    naive = client.post(
        "/v1/authorisations/amm-002/withdrawal-end",
        json={**body, "route": "IM", "last_administration": "2027-09-07T14:30:00"},
    )
    assert naive.status_code == 422


def test_withdrawal_end_ct_rch_06(client: TestClient) -> None:
    """28 jours après une administration le 1er mars à 10 h : le 30 mars, formule à l'appui ; rien pour un usage
    interdit."""
    body = {
        "species": "bovins",
        "commodity": "viande et abats",
        "route": "IM",
        "last_administration": "2027-03-01T10:00:00+01:00",
    }
    r = client.post("/v1/authorisations/amm-017/withdrawal-end", json=body).json()
    assert r["outcome"] == "calculé" and float(r["period"]["value"]) == 28
    assert r["earliest"].startswith("2027-03-30T00:00:00")
    assert r["formula"] == "2027-03-01 10:00 + 28 × 24 h = 2027-03-29 10:00, arrondi au début du jour suivant"
    assert r["message"].startswith("Première collecte ou premier abattage possible à partir du 2027-03-30 00:00")
    forbidden = client.post("/v1/authorisations/amm-006/withdrawal-end", json={**body, "commodity": "lait"}).json()
    assert forbidden["outcome"] == "usage interdit"
    assert forbidden["earliest"] is None and forbidden["formula"] is None


def test_prohibited_use_rg_17_ct_reg_03(client: TestClient) -> None:
    body = {"species": "bovins", "last_administration": "2027-09-07T14:30:00+01:00", "route": "IM"}
    url = "/v1/authorisations/amm-006/withdrawal-end"
    dairy = "femelles dont le lait est destiné à la consommation"
    milk = client.post(url, json={**body, "commodity": "lait"}).json()
    assert milk["outcome"] == "usage interdit" and milk["earliest"] is None
    assert [(b["rule"], b["level"]) for b in milk["banners"]] == [("RG-17", "rouge")]
    # Vache laitière abattue : la denrée est la viande, mais l'animal est dans la catégorie interdite.
    cow = client.post(url, json={**body, "commodity": "viande et abats", "production_category": dairy}).json()
    assert cow["outcome"] == "usage interdit" and cow["period"]["commodity"] == "viande et abats"
    steer = client.post(url, json={**body, "commodity": "viande et abats", "production_category": "autre"}).json()
    assert steer["outcome"] == "calculé" and steer["banners"] == []
    unknown = client.post(url, json={**body, "commodity": "viande et abats"}).json()
    assert unknown["outcome"] == "calculé" and [b["level"] for b in unknown["banners"]] == ["orange"]

    check = client.post("/v1/authorisations/amm-006/use-check", json={"species": "bovins"}).json()
    assert check["categories"] == [dairy] and not check["prohibited"]
    check = client.post(
        "/v1/authorisations/amm-006/use-check", json={"species": "bovins", "production_category": dairy}
    ).json()
    assert check["prohibited"] and check["banners"][0]["level"] == "rouge"
    # Interdiction pour tous les animaux producteurs de denrées, sans aucun délai enregistré.
    all_food = client.post(
        "/v1/authorisations/amm-014/use-check", json={"species": "porcins", "commodity": "viande et abats"}
    ).json()
    assert all_food["prohibited"]


def test_batch_check_ct_alr_03(client: TestClient) -> None:
    hit = client.post(
        "/v1/batch-check", params=AS_OF, json={"authorisation_id": "amm-001", "batch_number": "L27-0412"}
    ).json()
    assert hit["answer"] == "lot visé par un rappel publié"
    miss = client.post(
        "/v1/batch-check", params=AS_OF, json={"authorisation_id": "amm-001", "batch_number": "X1"}
    ).json()
    assert miss["answer"] == "aucun rappel publié connu"
    assert hit["notice"] == miss["notice"] == "Ne constitue pas une authentification."


def test_alerts_by_jurisdiction(client: TestClient) -> None:
    alerts = client.get("/v1/alerts", params={"jurisdiction": "PB", **AS_OF}).json()
    assert alerts and all("PB" in a["jurisdictions"] for a in alerts)


def test_audit_chain_and_append_only(client: TestClient) -> None:
    from sqlalchemy.exc import DBAPIError

    from recallpharma.db.audit import record, verify_chain
    from recallpharma.db.session import session_factory

    with session_factory()() as session, session.begin():
        record(session, actor="test", action="lecture", object_type="authorisation", object_id="amm-001")
        assert verify_chain(session) is None
    with session_factory()() as session, pytest.raises(DBAPIError, match="Ajout seul"), session.begin():
        session.execute(text("UPDATE integration.audit_event SET actor = 'pirate'"))
    with session_factory()() as session, pytest.raises(DBAPIError, match="Ajout seul"), session.begin():
        session.execute(text("DELETE FROM reg.regulatory_event"))
