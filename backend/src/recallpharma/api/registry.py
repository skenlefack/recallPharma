"""Points d'accès de lecture du registre (M04, M06). Seules les fiches publiées sont visibles."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, object_session

from recallpharma.api import schemas as s
from recallpharma.api.problems import Problem
from recallpharma.config import get_settings
from recallpharma.db import mapping
from recallpharma.db import models as m
from recallpharma.db.documents import cited_by_published
from recallpharma.db.history import snapshot, spc_in_force, versions
from recallpharma.db.parameters import effective_at
from recallpharma.db.session import get_session
from recallpharma.domain.alerts import AlertState
from recallpharma.domain.batch import BatchRecall, check_batch
from recallpharma.domain.categories import BY_CODE, CATEGORIES, Category
from recallpharma.domain.curation import CRITICAL_FIELDS
from recallpharma.domain.evaluation import Assessment, applies_in, assess
from recallpharma.domain.evidence import field_evidence
from recallpharma.domain.history import Version, changes, known, version_at
from recallpharma.domain.identifiers import normalise_ma_number
from recallpharma.domain.model import Source, SourceNature
from recallpharma.domain.parameters import Effective
from recallpharma.domain.prohibitions import categories_for, check_use, restrictions_from
from recallpharma.domain.search_filters import FAMILY_BY_CODE, STATUSES, families_present, family_of
from recallpharma.domain.withdrawal import Outcome, compute_withdrawal_end

PUBLISHED_ALERT = AlertState.PUBLISHED.value

router = APIRouter(prefix="/v1", tags=["registre"])
DB = Annotated[Session, Depends(get_session)]

OFF_LABEL = (
    "Hors AMM dans cette juridiction : usage sous la seule responsabilité d'un vétérinaire, "
    "dans les conditions de la réglementation. Aucune date de fin n'est calculée."
)
NO_SPC = "RCP non disponible pour cette juridiction."


def resolve_as_of(as_of: date | None) -> date:
    return as_of or get_settings().reference_date or date.today()


AsOf = Annotated[date | None, Query(description="Date d'effet (défaut : aujourd'hui)")]
KnownAt = Annotated[date | None, Query(description="Temps de connaissance : « ce que nous savions à cette date »")]


def _assessment_out(a: Assessment) -> s.AssessmentOut:
    return s.AssessmentOut(
        status=a.status.value,
        expiry_date=a.expiry.date,
        expiry_is_computed=a.expiry.computed,
        mentions=a.mentions,
        evidence=s.EvidenceOut(
            level=a.evidence.level.value, label=a.evidence.label, missing_for_a=a.evidence.missing_for_a
        ),
        banners=[s.BannerOut(rule=b.rule, level=b.level.value, text=b.text) for b in a.banners],
    )


def parameters(db: Session, as_of: date) -> Effective:
    """Paramètres en vigueur à la date demandée (EXF-ADM-04) : textes des bandeaux, délai de revérification."""
    return effective_at(db, as_of)


def _assess(
    row: m.Authorisation,
    as_of: date,
    known_at: date | None = None,
    params: Effective | None = None,
    version: Version | None = None,
) -> Assessment:
    if params is None:
        session = object_session(row)
        assert session is not None
        params = parameters(session, as_of)
    ma = mapping.authorisation(row)
    if version is not None:  # valeurs en vigueur à la date demandée (EXF-REF-07)
        ma = mapping.with_version(ma, version)
    return assess(
        ma,
        params.jurisdiction(mapping.jurisdiction(row.jurisdiction)),
        [mapping.substance(c.substance) for c in row.product.components],
        as_of=as_of,
        known_at=known_at,
        texts=params.texts,
    )


def _published(db: Session, authorisation_id: str) -> m.Authorisation:
    """AMM publiée, désignée par son identifiant technique ou par son identifiant public (EXD-02)."""
    row = db.get(m.Authorisation, authorisation_id) or db.scalar(
        select(m.Authorisation).where(m.Authorisation.public_id == authorisation_id)
    )
    if row is None or row.publication_state != "publiée":
        raise Problem(404, "not_found", "AMM inconnue ou non publiée")
    return row


@router.get("/jurisdictions", response_model=list[s.JurisdictionOut])
def list_jurisdictions(db: DB) -> list[s.JurisdictionOut]:
    rows = db.scalars(select(m.Jurisdiction).order_by(m.Jurisdiction.code))
    return [
        s.JurisdictionOut(code=j.code, name=j.name, kind=j.kind, timezone=j.timezone, members=j.members) for j in rows
    ]


@router.get("/substances", response_model=list[s.SubstanceOut])
def list_substances(db: DB) -> list[s.SubstanceOut]:
    rows = db.scalars(select(m.Substance).order_by(m.Substance.inn_name))
    return [
        s.SubstanceOut(
            id=x.id,
            inn_name=x.inn_name,
            atcvet_code=x.atcvet_code,
            who_category=x.who_category,
            woah_category=x.woah_category,
        )
        for x in rows
    ]


def _in_category(category: Category) -> Select[str]:
    """AMM dont au moins une substance a un code ATCvet de la catégorie."""
    return (
        select(m.ProductComponent.product_id)
        .join(m.Substance, m.Substance.id == m.ProductComponent.substance_id)
        .where(or_(*(m.Substance.atcvet_code.startswith(p) for p in category.atcvet_prefixes)))
    )


@router.get("/categories", response_model=list[s.CategoryOut])
def list_categories(db: DB) -> list[s.CategoryOut]:
    out = []
    for c in CATEGORIES:
        count = db.scalar(
            select(func.count(m.Authorisation.id))
            .where(m.Authorisation.publication_state == "publiée")
            .where(m.Authorisation.product_id.in_(_in_category(c)))
        )
        out.append(s.CategoryOut(code=c.code, label=c.label, description=c.description, count=count or 0))
    return out


@router.get("/search", response_model=s.SearchResult)
def search(
    db: DB,
    q: Annotated[
        str | None, Query(min_length=2, max_length=100, description="Nom, substance, n° d'AMM ou titulaire")
    ] = None,
    category: Annotated[str | None, Query(description="Catégorie de médicament (voir /v1/categories)")] = None,
    jurisdiction: str | None = None,
    species: Annotated[str | None, Query(max_length=50, description="Espèce cible (voir /v1/search/filters)")] = None,
    form: Annotated[str | None, Query(description="Famille de forme pharmaceutique (voir /v1/search/filters)")] = None,
    status: Annotated[str | None, Query(description="Statut calculé à la date demandée (RG-03)")] = None,
    applicable_only: Annotated[
        bool, Query(description="Seulement les AMM qui valent dans la juridiction demandée (RG-05)")
    ] = False,
    as_of: AsOf = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> s.SearchResult:
    """Recherche plein texte, par catégorie ou par filtres (CT-RCH-01, CT-RCH-02) ; les filtres se cumulent."""
    if q is None and category is None and species is None and form is None and status is None:
        raise Problem(422, "validation", "Indiquer un texte à rechercher, une catégorie ou un filtre")
    if category is not None and category not in BY_CODE:
        raise Problem(422, "validation", "Catégorie inconnue")
    if form is not None and form not in FAMILY_BY_CODE:
        raise Problem(422, "validation", "Famille de forme inconnue")
    if status is not None and status not in STATUSES:
        raise Problem(422, "validation", "Statut inconnu")
    if applicable_only and jurisdiction is None:
        raise Problem(422, "validation", "Indiquer la juridiction pour ne garder que les AMM qui y valent")
    day = resolve_as_of(as_of)
    params = parameters(db, day)
    unaccent = func.reg.f_unaccent
    stmt = (
        select(m.Authorisation.id)
        .join(m.Product, m.Authorisation.product_id == m.Product.id)
        .join(m.ProductComponent, m.ProductComponent.product_id == m.Product.id)
        .join(m.Substance, m.Substance.id == m.ProductComponent.substance_id)
        .where(m.Authorisation.publication_state == "publiée")
        .group_by(m.Authorisation.id, m.Product.id)
    )
    # Le statut est calculé après coup : sans texte, ou avec un filtre de statut, toute la sélection est évaluée.
    if q is not None and status is None and not applicable_only:
        stmt = stmt.limit(limit * 3)
    if species is not None:
        stmt = stmt.where(m.Product.target_species.contains([species]))
    if category is not None:
        stmt = stmt.where(m.Authorisation.product_id.in_(_in_category(BY_CODE[category])))
    if q is None:
        stmt = stmt.order_by(m.Product.name, m.Authorisation.id)
    else:
        term = unaccent(func.lower(q))
        pattern = func.concat("%", term, "%")
        number = f"%{normalise_ma_number(q)}%"
        score = func.greatest(
            func.similarity(unaccent(func.lower(m.Product.designation)), term),
            func.similarity(unaccent(func.lower(m.Product.name)), term),
            func.coalesce(func.max(func.similarity(unaccent(func.lower(m.Substance.inn_name)), term)), 0),
        )
        stmt = stmt.where(
            or_(
                unaccent(func.lower(m.Product.designation)).like(pattern),
                unaccent(func.lower(m.Product.name)).like(pattern),
                unaccent(func.lower(m.Substance.inn_name)).like(pattern),
                unaccent(func.lower(m.Authorisation.holder)).like(pattern),
                m.Authorisation.ma_number_normalized.like(number),
                func.similarity(unaccent(func.lower(m.Substance.inn_name)), term) > 0.4,  # fautes de frappe
                func.similarity(unaccent(func.lower(m.Product.name)), term) > 0.4,
            )
        ).order_by(score.desc(), m.Authorisation.id)
    ranked = list(db.scalars(stmt))
    rows = {r.id: r for r in db.scalars(select(m.Authorisation).where(m.Authorisation.id.in_(ranked)))}
    hits: list[s.SearchHit] = []
    for row in (rows[i] for i in ranked):
        if form is not None and family_of(row.product.pharmaceutical_form) != FAMILY_BY_CODE[form]:
            continue
        juris = mapping.jurisdiction(row.jurisdiction)
        applies = jurisdiction is None or applies_in(juris, jurisdiction)
        if applicable_only and not applies:
            continue
        assessment = _assess(row, day, params=params)
        if status is not None and assessment.status.value != status:
            continue
        hits.append(
            s.SearchHit(
                authorisation_id=row.id,
                public_id=row.public_id,
                ma_number=row.ma_number,
                jurisdiction=row.jurisdiction_code,
                applies_to_requested=applies,
                product_id=row.product.id,
                product_name=row.product.name,
                designation=row.product.designation,
                holder=row.holder,
                substances=[c.substance.inn_name for c in row.product.components],
                assessment=_assessment_out(assessment),
            )
        )
    hits.sort(key=lambda h: not h.applies_to_requested)  # tri stable : pertinence conservée
    hits = hits[:limit]
    notice = None
    if jurisdiction is not None and not any(h.applies_to_requested for h in hits):
        notice = params.texts.not_authorised_here  # RG-16 : jamais « interdit »
    return s.SearchResult(
        query=q or "",
        category=category,
        jurisdiction=jurisdiction,
        species=species,
        form=form,
        status=status,
        applicable_only=applicable_only,
        as_of=day,
        hits=hits,
        notice=notice,
    )


@router.get("/search/filters", response_model=s.SearchFiltersOut)
def search_filters(db: DB) -> s.SearchFiltersOut:
    """Valeurs proposées par les filtres : espèces et familles de forme présentes parmi les AMM publiées."""
    published = (
        select(m.Product)
        .join(m.Authorisation, m.Authorisation.product_id == m.Product.id)
        .where(m.Authorisation.publication_state == "publiée")
        .distinct()
    )
    products = list(db.scalars(published))
    return s.SearchFiltersOut(
        species=sorted({sp for p in products for sp in p.target_species}),
        forms=[
            s.FormFamilyOut(code=f.code, label=f.label)
            for f in families_present(p.pharmaceutical_form for p in products)
        ],
        statuses=list(STATUSES),
    )


def _alert_out(a: m.SafetyNotice) -> s.AlertOut:
    return s.AlertOut(
        id=a.id,
        type=a.type,
        level=a.level,
        jurisdictions=a.jurisdictions,
        authorisation_ids=a.authorisation_ids,
        batch_numbers=a.batch_numbers,
        unlisted_product=a.unlisted_product,
        published_at=a.published_at,
        closed_at=a.closed_at,
        text=a.text,
    )


@router.get("/authorisations/{authorisation_id}", response_model=s.ProductSheet)
def product_sheet(db: DB, authorisation_id: str, as_of: AsOf = None, known_at: KnownAt = None) -> s.ProductSheet:
    row = _published(db, authorisation_id)
    day = resolve_as_of(as_of)
    p, j = row.product, row.jurisdiction
    history = versions(db, row.id)
    version = version_at(history, day, known_at)
    attrs = dict(version.values) if version else snapshot(row)
    spc = spc_in_force(row, day, known_at)
    alerts = db.scalars(
        select(m.SafetyNotice)
        .where(
            m.SafetyNotice.authorisation_ids.contains([row.id]),
            m.SafetyNotice.published_at <= day,
            m.SafetyNotice.state == PUBLISHED_ALERT,
        )
        .order_by(m.SafetyNotice.published_at.desc())
    )
    return s.ProductSheet(
        authorisation_id=row.id,
        public_id=row.public_id,
        as_of=day,
        known_at=known_at,
        identity={
            "product_id": p.id,
            "name": p.name,
            "designation": p.designation,
            "pharmaceutical_form": p.pharmaceutical_form,
            "product_type": p.product_type,
            "routes": p.routes,
            "target_species": p.target_species,
        },
        components=[
            s.ComponentOut(
                substance=c.substance.inn_name,
                strength_as_stated=c.strength_as_stated,
                strength_value=c.strength_value,
                strength_unit=c.strength_unit,
                strength_basis=c.strength_basis,
                who_category=c.substance.who_category,
                woah_category=c.substance.woah_category,
            )
            for c in p.components
        ],
        jurisdiction=s.JurisdictionOut(code=j.code, name=j.name, kind=j.kind, timezone=j.timezone, members=j.members),
        valid_in=[
            s.JurisdictionOut(code=x.code, name=x.name, kind=x.kind, timezone=x.timezone, members=x.members)
            for x in db.scalars(select(m.Jurisdiction).order_by(m.Jurisdiction.code))
            if applies_in(mapping.jurisdiction(j), x.code) and x.kind != "communauté"
        ],
        regulation={
            "ma_number": attrs["ma_number"],
            "procedure": attrs["procedure"],
            "holder": attrs["holder"],
            "manufacturer": attrs["manufacturer"],
            "dispensing_condition": attrs["dispensing_condition"],
            "grant_date": date.fromisoformat(attrs["grant_date"]),
            "validations": row.validations,
            "last_verified_at": row.last_verified_at,
        },
        events=[
            s.EventOut(
                type=e.type,
                decision_date=e.decision_date,
                effective_date=e.effective_date,
                end_date=e.end_date,
                reason=e.reason,
            )
            for e in row.events
            if e.effective_date <= day and (known_at is None or e.recorded_at.date() <= known_at)
        ],
        assessment=_assessment_out(_assess(row, day, known_at, version=version)),
        spc=s.SpcOut(
            version_label=spc.version_label,
            valid_from=spc.valid_from,
            languages=spc.languages,
            posology=spc.posology,
            contraindications=spc.contraindications,
            withdrawal_periods=[_withdrawal_out(w) for w in spc.withdrawal_periods],
            restrictions=spc.restrictions,
        )
        if spc
        else None,
        spc_notice=None if spc else NO_SPC,
        spc_versions=[
            s.SpcVersionRef(
                version_label=v.version_label,
                valid_from=v.valid_from,
                recorded_at=v.recorded_at,
                shown=spc is not None and v.id == spc.id,
            )
            for v in known(row.spc_versions, known_at)
        ],
        source=s.SourceOut(
            nature=row.source.nature,
            title=row.source.title,
            document_date=row.source.document_date,
            latest_edition=row.source.latest_edition,
        )
        if row.source
        else None,
        provenance=_provenance(db, row, day, spc),
        history=[
            s.ChangeOut(
                field=ch.field,
                label=ch.label,
                before=ch.before,
                after=ch.after,
                valid_from=ch.valid_from,
                recorded_at=ch.recorded_at,
            )
            for ch in changes(history, known_at)
        ],
        alerts=[_alert_out(a) for a in alerts],
    )


def _provenance(db: Session, row: m.Authorisation, day: date, spc: m.SpcVersion | None) -> list[s.FieldSourceOut]:
    """CT-RCH-03 : pour chaque donnée critique, le document et la page cités par la proposition qui a publié le RCP
    affiché, sinon la source de la fiche ; le niveau de preuve est calculé avec cette source (RG-14)."""
    proposal = db.get(m.Proposal, spc.proposal_id) if spc and spc.proposal_id else None
    cited = proposal.provenance if proposal else {}
    params = parameters(db, day)
    ma, juris = mapping.authorisation(row), params.jurisdiction(mapping.jurisdiction(row.jurisdiction))
    documents: dict[int, m.SourceDocument | None] = {}
    out = []
    for f in CRITICAL_FIELDS:
        ref = cited.get(f.key) or {}
        doc_id = ref.get("document_id") or row.source_document_id
        if doc_id is not None and doc_id not in documents:
            documents[doc_id] = db.get(m.SourceDocument, doc_id)
        doc = documents.get(doc_id) if doc_id is not None else None
        source = Source(SourceNature(doc.nature), doc.title, doc.document_date, doc.latest_edition) if doc else None
        evidence = field_evidence(ma, juris, day, source)
        out.append(
            s.FieldSourceOut(
                field=f.key,
                label=f.label,
                document_id=doc.id if doc else None,
                title=doc.title if doc else None,
                nature=doc.nature if doc else None,
                document_date=doc.document_date if doc else None,
                page=int(ref["page"]) if ref.get("page") else None,
                zone=ref.get("zone"),
                file_available=bool(doc and doc.storage_key),
                verified_at=row.last_verified_at,
                evidence=s.EvidenceOut(
                    level=evidence.level.value, label=evidence.label, missing_for_a=evidence.missing_for_a
                ),
            )
        )
    return out


@router.get("/documents/{document_id}/file", response_class=FileResponse)
def public_document_file(db: DB, document_id: int) -> FileResponse:
    """CT-RCH-03 : le document cité par une fiche publiée, ouvert dans le navigateur (lien « p. N » de la fiche).
    Un document qui n'est la source d'aucune fiche publiée reste réservé au circuit de validation."""
    doc = db.get(m.SourceDocument, document_id)
    if doc is None or doc.storage_key is None or not cited_by_published(db, document_id):
        raise Problem(404, "not_found", "Document introuvable ou non cité par une fiche publiée")
    path = Path(get_settings().storage_dir) / doc.storage_key
    if not path.is_file():
        raise Problem(404, "not_found", "Fichier absent du stockage")
    return FileResponse(
        path,
        media_type=doc.media_type or "application/octet-stream",
        filename=doc.filename or f"document-{doc.id}",
        content_disposition_type="inline",
        headers={"cache-control": "public, max-age=300", "x-content-type-options": "nosniff"},
    )


def _withdrawal_out(w: m.WithdrawalPeriod) -> s.WithdrawalOut:
    return s.WithdrawalOut(
        species=w.species,
        commodity=w.commodity,
        route=w.route,
        dose_condition=w.dose_condition,
        kind=w.kind,
        value=w.value,
        unit=w.unit,
    )


@router.post("/authorisations/{authorisation_id}/withdrawal-end", response_model=s.WithdrawalResponse)
def withdrawal_end(db: DB, authorisation_id: str, body: s.WithdrawalRequest) -> s.WithdrawalResponse:
    """RG-21. Plusieurs délais possibles sans voie pour les départager : erreur, aucun délai retenu par défaut."""
    row = _published(db, authorisation_id)
    if body.last_administration.tzinfo is None:
        raise Problem(422, "naive_datetime", "La date de dernière administration doit porter son fuseau horaire")
    spc = spc_in_force(row, resolve_as_of(None))
    if spc is None:
        raise Problem(404, "no_spc", NO_SPC)
    banners = check_use(restrictions_from(spc.restrictions), body.species, body.production_category, body.commodity)
    candidates = [
        w
        for w in spc.withdrawal_periods
        if w.species == body.species
        and w.commodity == body.commodity
        and (body.route is None or w.route is None or w.route == body.route)
    ]
    tz = row.jurisdiction.timezone
    banners_out = [s.BannerOut(rule=b.rule, level=b.level.value, text=b.text) for b in banners]
    prohibition = next((b for b in banners if b.level.value == "rouge"), None)
    if prohibition is not None:
        # RG-17 : l'interdit l'emporte sur tout délai ; aucune date n'est calculée.
        return s.WithdrawalResponse(
            outcome=Outcome.PROHIBITED.value,
            message=prohibition.text,
            earliest=None,
            formula=None,
            timezone=tz,
            period=_withdrawal_out(candidates[0]) if len(candidates) == 1 else None,
            banners=banners_out,
        )
    if not candidates:
        raise Problem(422, "off_label", OFF_LABEL)  # RG-18
    if len(candidates) > 1:
        raise Problem(
            409,
            "ambiguous_withdrawal_period",
            "Plusieurs délais correspondent : préciser la voie ou la posologie",
            candidates=[_withdrawal_out(w).model_dump(mode="json") for w in candidates],
        )
    period = candidates[0]
    result = compute_withdrawal_end(mapping.withdrawal(period), body.last_administration, tz, body.water_temperature_c)
    return s.WithdrawalResponse(
        outcome=result.outcome.value,
        message=result.message,
        earliest=result.earliest,
        formula=result.formula,
        timezone=tz,
        period=_withdrawal_out(period),
        banners=banners_out,
    )


@router.post("/authorisations/{authorisation_id}/use-check", response_model=s.UseCheckResponse)
def use_check(db: DB, authorisation_id: str, body: s.UseCheckRequest) -> s.UseCheckResponse:
    """RG-17 : l'usage demandé (espèce, catégorie de production, denrée) est-il interdit par le RCP ?"""
    row = _published(db, authorisation_id)
    spc = spc_in_force(row, resolve_as_of(None))
    if spc is None:
        raise Problem(404, "no_spc", NO_SPC)
    restrictions = restrictions_from(spc.restrictions)
    banners = check_use(restrictions, body.species, body.production_category, body.commodity)
    return s.UseCheckResponse(
        prohibited=any(b.level.value == "rouge" for b in banners),
        banners=[s.BannerOut(rule=b.rule, level=b.level.value, text=b.text) for b in banners],
        categories=categories_for(restrictions, body.species),
    )


@router.get("/alerts", response_model=list[s.AlertOut])
def list_alerts(db: DB, jurisdiction: str | None = None, as_of: AsOf = None) -> list[s.AlertOut]:
    day = resolve_as_of(as_of)
    stmt = select(m.SafetyNotice).where(m.SafetyNotice.published_at <= day, m.SafetyNotice.state == PUBLISHED_ALERT)
    if jurisdiction:
        stmt = stmt.where(m.SafetyNotice.jurisdictions.contains([jurisdiction]))
    return [_alert_out(a) for a in db.scalars(stmt.order_by(m.SafetyNotice.published_at.desc()))]


@router.post("/batch-check", response_model=s.BatchCheckResponse)
def batch_check(db: DB, body: s.BatchCheckRequest, as_of: AsOf = None) -> s.BatchCheckResponse:
    """RG-22 : « lot visé par un rappel publié » ou « aucun rappel publié connu », jamais « authentique »."""
    authorisation_id = _published(db, body.authorisation_id).id
    rows = db.scalars(
        select(m.SafetyNotice).where(
            m.SafetyNotice.authorisation_ids.contains([authorisation_id]),
            func.cardinality(m.SafetyNotice.batch_numbers) > 0,
            m.SafetyNotice.state == PUBLISHED_ALERT,
        )
    )
    recalls = [
        BatchRecall(r.id, authorisation_id, frozenset(r.batch_numbers), r.published_at, r.closed_at) for r in rows
    ]
    result = check_batch(authorisation_id, body.batch_number, recalls, resolve_as_of(as_of))
    return s.BatchCheckResponse(answer=result.answer, notice=result.notice, alert_ids=list(result.alert_ids))
