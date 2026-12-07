"""Référentiel : substances (EXF-REF-01, CU-01), classement des antimicrobiens (EXF-AMR-01) et présentations
(EXF-REF-03, RG-31).

La lecture est ouverte comme la fiche. La création et la modification reviennent aux rôles du circuit de validation
et sont tracées au journal chaîné (RG-33) ; un code ATCvet absent de l'index chargé est refusé (CT-REF-01).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from recallpharma.api import schemas as s
from recallpharma.api.curation import DB, ActorDep
from recallpharma.api.presentations import presentation_out
from recallpharma.api.problems import Problem
from recallpharma.db import models as m
from recallpharma.db.audit import record
from recallpharma.db.session import get_session
from recallpharma.domain import curation as c
from recallpharma.domain import substances as sb
from recallpharma.domain.banners import who_banner
from recallpharma.domain.model import WhoCategory

router = APIRouter(tags=["référentiel"])
ReadDB = Annotated[Session, Depends(get_session)]


def substance_out(x: m.Substance) -> s.SubstanceOut:
    return s.SubstanceOut(
        id=x.id,
        inn_name=x.inn_name,
        synonyms=x.synonyms,
        cas_number=x.cas_number,
        atcvet_code=x.atcvet_code,
        is_antimicrobial=x.is_antimicrobial,
        antimicrobial_class=x.antimicrobial_class,
        who_category=x.who_category,
        who_list_version=x.who_list_version,
        woah_category=x.woah_category,
        woah_list_version=x.woah_list_version,
    )


# --- Lecture ---------------------------------------------------------------------------------------


@router.get("/v1/substances", response_model=list[s.SubstanceOut])
def list_substances(
    db: ReadDB,
    q: Annotated[
        str | None, Query(min_length=2, max_length=100, description="Dénomination, synonyme, n° CAS ou code ATCvet")
    ] = None,
) -> list[s.SubstanceOut]:
    """Substances du référentiel ; `q` trouve une substance par l'un de ses synonymes (CT-REF-01)."""
    stmt = select(m.Substance).order_by(m.Substance.inn_name)
    if q is not None:
        unaccent = func.reg.f_unaccent
        pattern = func.concat("%", unaccent(func.lower(q.strip())), "%")
        stmt = stmt.where(
            or_(
                unaccent(func.lower(m.Substance.inn_name)).like(pattern),
                unaccent(func.lower(func.array_to_string(m.Substance.synonyms, " | "))).like(pattern),
                m.Substance.cas_number == q.strip(),
                m.Substance.atcvet_code == q.strip().upper(),
            )
        )
    return [substance_out(x) for x in db.scalars(stmt)]


@router.get("/v1/substances/{substance_id}", response_model=s.SubstanceSheet)
def substance_sheet(db: ReadDB, substance_id: str) -> s.SubstanceSheet:
    """Fiche de la substance : code ATCvet et ses groupes, catégories de l'OMSA et de l'OMS avec la version des listes
    (CT-AMR-01)."""
    x = db.get(m.Substance, substance_id)
    if x is None:
        raise Problem(404, "not_found", "Substance inconnue")
    term = db.get(m.AtcvetTerm, x.atcvet_code) if x.atcvet_code else None
    levels = []
    if x.atcvet_code:
        found = {
            t.code: t.label
            for t in db.scalars(select(m.AtcvetTerm).where(m.AtcvetTerm.code.in_(sb.atcvet_ancestors(x.atcvet_code))))
        }
        levels = [s.AtcvetLevelOut(code=k, label=found[k]) for k in sb.atcvet_ancestors(x.atcvet_code) if k in found]
    banner = who_banner(WhoCategory(x.who_category) if x.who_category else None)
    count = db.scalar(
        select(func.count(func.distinct(m.Authorisation.id)))
        .join(m.ProductComponent, m.ProductComponent.product_id == m.Authorisation.product_id)
        .where(m.ProductComponent.substance_id == x.id, m.Authorisation.publication_state == "publiée")
    )
    return s.SubstanceSheet(
        **substance_out(x).model_dump(),
        atcvet_label=term.label if term else None,
        atcvet_edition=term.edition if term else None,
        atcvet_levels=levels,
        woah_label=sb.WOAH_CATEGORIES.get(x.woah_category or ""),
        banners=[s.BannerOut(rule=banner.rule, level=banner.level.value, text=banner.text)] if banner else [],
        authorisations=count or 0,
    )


# --- Écriture (circuit de validation) ----------------------------------------------------------------


def _entry(body: s.SubstanceIn) -> sb.SubstanceEntry:
    return sb.SubstanceEntry(
        inn_name=body.inn_name,
        synonyms=tuple(body.synonyms),
        cas_number=body.cas_number,
        atcvet_code=body.atcvet_code,
        is_antimicrobial=body.is_antimicrobial,
        antimicrobial_class=body.antimicrobial_class,
        who_category=body.who_category,
        who_list_version=body.who_list_version,
        woah_category=body.woah_category,
        woah_list_version=body.woah_list_version,
    )


def _checked(db: Session, body: s.SubstanceIn, own_id: str | None = None) -> sb.SubstanceEntry:
    """Contrôles du domaine, puis unicité : un nom ne désigne qu'une substance, un numéro CAS aussi."""

    def known(code: str) -> bool:
        term = db.get(m.AtcvetTerm, code)
        return term is not None and not term.obsolete

    entry = sb.check_substance(_entry(body), known)
    others = [x for x in db.scalars(select(m.Substance)) if x.id != own_id]
    if (taken := sb.name_clash(entry, ((x.inn_name, x.synonyms) for x in others))) is not None:
        raise Problem(409, "name_taken", f"« {taken} » désigne déjà une autre substance")
    if entry.cas_number and any(x.cas_number == entry.cas_number for x in others):
        raise Problem(409, "cas_taken", f"Numéro CAS déjà attribué à une autre substance : {entry.cas_number}")
    return entry


def _apply(x: m.Substance, entry: sb.SubstanceEntry) -> None:
    values: dict[str, Any] = asdict(entry)
    values["synonyms"] = list(entry.synonyms)
    for key, value in values.items():
        setattr(x, key, value)


def _next_substance_id(db: Session) -> str:
    numbers = [
        int(i.removeprefix("sub-")) for i in db.scalars(select(m.Substance.id)) if i.removeprefix("sub-").isdigit()
    ]
    return f"sub-{max(numbers, default=0) + 1:02d}"


@router.post("/v1/curation/substances", response_model=s.SubstanceOut, status_code=201)
def create_substance(db: DB, actor: ActorDep, body: s.SubstanceIn) -> s.SubstanceOut:
    """CU-01 : substance avec synonymes et codes, classement antimicrobien et version des listes."""
    sb.check_reference_editor(actor, shared=True)
    entry = _checked(db, body)
    x = m.Substance(id=_next_substance_id(db))
    _apply(x, entry)
    db.add(x)
    db.flush()
    out = substance_out(x)
    record(
        db,
        actor=actor.id,
        action="substance.created",
        object_type="substance",
        object_id=x.id,
        after=out.model_dump(mode="json"),
        reason=None,
    )
    return out


@router.put("/v1/curation/substances/{substance_id}", response_model=s.SubstanceOut)
def update_substance(db: DB, actor: ActorDep, substance_id: str, body: s.SubstanceUpdate) -> s.SubstanceOut:
    """Modification motivée (RG-33). La dénomination d'une substance déjà présente dans un produit ne change pas :
    les listes de substances interdites la citent (RG-19) ; un autre nom s'ajoute en synonyme."""
    sb.check_reference_editor(actor, shared=True)
    x = db.get(m.Substance, substance_id, with_for_update=True)
    if x is None:
        raise Problem(404, "not_found", "Substance inconnue")
    entry = _checked(db, body, own_id=x.id)
    used = db.scalar(
        select(func.count()).select_from(m.ProductComponent).where(m.ProductComponent.substance_id == x.id)
    )
    if entry.inn_name != x.inn_name and used:
        raise Problem(
            409, "inn_in_use", "Dénomination d'une substance déjà employée par un produit : l'ajouter en synonyme"
        )
    before = substance_out(x).model_dump(mode="json")
    _apply(x, entry)
    out = substance_out(x)
    record(
        db,
        actor=actor.id,
        action="substance.updated",
        object_type="substance",
        object_id=x.id,
        before=before,
        after=out.model_dump(mode="json"),
        reason=body.reason,
    )
    return out


def _product_jurisdictions(db: Session, product_id: str) -> list[str]:
    return list(
        db.scalars(select(m.Authorisation.jurisdiction_code).where(m.Authorisation.product_id == product_id).distinct())
    )


@router.get("/v1/curation/products", response_model=list[s.ProductRow])
def list_products(db: DB, actor: ActorDep) -> list[s.ProductRow]:
    """Produits et présentations, pour le back-office du référentiel."""
    if not actor.has(*c.CURATOR_ROLES):
        raise Problem(403, "forbidden", "Rôle de validation requis")
    return [
        s.ProductRow(
            id=p.id,
            name=p.name,
            designation=p.designation,
            presentations=[presentation_out(x) for x in p.presentations],
        )
        for p in db.scalars(select(m.Product).order_by(m.Product.id))
    ]


@router.post("/v1/curation/products/{product_id}/presentations", response_model=s.PresentationOut, status_code=201)
def add_presentation(db: DB, actor: ActorDep, product_id: str, body: s.PresentationIn) -> s.PresentationOut:
    """EXF-REF-03 : conditionnement, contenance et unité ; la quantité de substance active est calculée (RG-31). Une
    contenance qu'aucune teneur ne permet d'exprimer (des comprimés pour une solution) est refusée."""
    sb.check_reference_editor(actor)
    product = db.get(m.Product, product_id)
    if product is None:
        raise Problem(404, "not_found", "Produit inconnu")
    c.check_scope(actor, *_product_jurisdictions(db, product_id))
    container, unit = " ".join(body.container.split()), body.pack_size_unit.strip()
    if any(
        p.container == container and p.pack_size_value == body.pack_size_value and p.pack_size_unit == unit
        for p in product.presentations
    ):
        raise Problem(409, "duplicate", "Présentation déjà enregistrée pour ce produit")
    presentation = m.Presentation(
        container=container, pack_size_value=body.pack_size_value, pack_size_unit=unit, recorded_by=actor.id
    )
    product.presentations.append(presentation)
    db.flush()
    out = presentation_out(presentation)
    refused = [q.notice for q, comp in zip(out.quantities, product.components, strict=True) if not comp.is_ambiguous]
    if refused and all(refused):
        raise Problem(422, "validation", refused[0] or "Contenance incompatible avec la teneur")
    record(
        db,
        actor=actor.id,
        action="presentation.added",
        object_type="product",
        object_id=product.id,
        after=out.model_dump(mode="json"),
        reason=body.reason,
    )
    return out
