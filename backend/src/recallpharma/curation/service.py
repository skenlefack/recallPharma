"""Cas d'usage du circuit de validation : persistance, verrous, historique et journal d'audit (RG-33)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from recallpharma.curation.publication import payload_from_authorisation, publish, removed_events
from recallpharma.db import models as m
from recallpharma.db.audit import record
from recallpharma.domain import curation as c
from recallpharma.domain.identifiers import normalise_ma_number
from recallpharma.domain.list_import import (
    ImportContext,
    ImportedRow,
    RowError,
    check_rows,
    fold,
    normalise_headers,
)


def actor_for(session: Session, account_id: str) -> c.Actor:
    account = session.get(m.Account, account_id)
    if account is None or not account.active:
        raise c.WorkflowError("unknown_account", "Compte inconnu ou désactivé")
    return c.Actor(account.id, frozenset(account.roles), frozenset(account.jurisdictions))


def actor_for_login(session: Session, login: str, roles: frozenset[str]) -> c.Actor:
    """Compte authentifié par Keycloak : le fournisseur d'identité fait foi pour les rôles, recopiés dans le
    compte (clé des traces) avec une entrée d'audit quand ils changent."""
    account = session.scalars(select(m.Account).where(m.Account.login == login)).one_or_none()
    if account is None or not account.active:
        raise c.WorkflowError("unknown_account", "Compte inconnu ou désactivé")
    if frozenset(account.roles) != roles:
        record(
            session,
            actor=account.id,
            action="account.roles_synced",
            object_type="account",
            object_id=account.id,
            before={"roles": sorted(account.roles)},
            after={"roles": sorted(roles)},
            reason="rôles reçus du fournisseur d'identité",
        )
        account.roles = sorted(roles)
    return c.Actor(account.id, roles, frozenset(account.jurisdictions))


SOURCE_DISPUTE = "sources"


def _snapshot(p: m.Proposal) -> c.ProposalSnapshot:
    return c.ProposalSnapshot(
        c.ProposalState(p.state),
        p.prepared_by,
        p.first_validator,
        p.second_validator,
        source_dispute=any(d.get("kind") == SOURCE_DISPUTE for d in p.discrepancies or []),
    )


def _locked(session: Session, proposal_id: int) -> m.Proposal:
    p = session.scalars(select(m.Proposal).where(m.Proposal.id == proposal_id).with_for_update()).one_or_none()
    if p is None:
        raise c.WorkflowError("not_found", "Proposition inconnue")
    return p


def _jurisdiction_of(session: Session, authorisation_id: str | None) -> str | None:
    row = session.get(m.Authorisation, authorisation_id) if authorisation_id else None
    return row.jurisdiction_code if row is not None else None


def _check_scope(session: Session, actor: c.Actor, p: m.Proposal) -> None:
    """CT-ADM-01 : la proposition et l'AMM qu'elle met à jour sont dans le périmètre de l'acteur."""
    c.check_scope(actor, p.payload.get("jurisdiction"), _jurisdiction_of(session, p.authorisation_id))


def _step(
    session: Session, p: m.Proposal, actor: c.Actor, action: str, before: str, detail: dict[str, Any] | None = None
) -> None:
    session.add(
        m.ProposalStep(
            proposal_id=p.id, actor=actor.id, action=action, from_state=before, to_state=p.state, detail=detail or {}
        )
    )
    record(
        session,
        actor=actor.id,
        action=f"proposition:{action}",
        object_type="proposal",
        object_id=str(p.id),
        before={"state": before},
        after={"state": p.state, "revision": p.revision, **(detail or {})},
        reason=(detail or {}).get("reason"),
    )
    p.updated_at = datetime.now(UTC)
    session.flush()


def _set_dispute(session: Session, p: m.Proposal, value: bool) -> None:
    """RG-11 : pendant le litige, la version publiée reste visible « en cours de vérification »."""
    if p.authorisation_id:
        row = session.get(m.Authorisation, p.authorisation_id)
        if row is not None and row.publication_state == c.ProposalState.PUBLISHED.value:
            row.dispute_open = value


def create(
    session: Session,
    actor: c.Actor,
    payload: dict[str, Any],
    provenance: dict[str, Any],
    authorisation_id: str | None = None,
    origin: str = "saisie",
) -> m.Proposal:
    c.check_prepare(actor)
    if authorisation_id is not None and session.get(m.Authorisation, authorisation_id) is None:
        raise c.WorkflowError("not_found", "AMM inconnue")
    c.check_scope(actor, payload.get("jurisdiction"), _jurisdiction_of(session, authorisation_id))
    p = m.Proposal(
        authorisation_id=authorisation_id,
        state=c.ProposalState.PROPOSED.value,
        origin=origin,
        payload=payload,
        provenance=provenance,
        prepared_by=actor.id,
        revision=1,
    )
    session.add(p)
    session.flush()
    _step(session, p, actor, "création", c.ProposalState.PROPOSED.value, {"origin": origin})
    return p


def _registered_numbers(session: Session) -> frozenset[tuple[str, str]]:
    """Numéros déjà pris (RG-01) : AMM du registre et propositions encore dans le circuit."""
    taken = {
        (j, n)
        for j, n in session.execute(select(m.Authorisation.jurisdiction_code, m.Authorisation.ma_number_normalized))
    }
    open_states = [s.value for s in c.ProposalState if s not in c.FINAL_STATES]
    for payload in session.scalars(select(m.Proposal.payload).where(m.Proposal.state.in_(open_states))):
        if payload.get("jurisdiction") and payload.get("ma_number"):
            taken.add((str(payload["jurisdiction"]), normalise_ma_number(str(payload["ma_number"]))))
    return frozenset(taken)


def import_list(
    session: Session, actor: c.Actor, document_id: int, filename: str, headers: list[str], rows: list[dict[str, str]]
) -> tuple[list[tuple[ImportedRow, m.Proposal]], list[RowError]]:
    """CU-13 : chaque ligne valide devient une proposition (origine « import ») qui cite la liste officielle
    déposée, à la page de la ligne ; les lignes erronées sont rendues avec leur motif. Rien n'est publié."""
    c.check_prepare(actor)
    doc = session.get(m.SourceDocument, document_id)
    if doc is None:
        raise c.WorkflowError("not_found", "Document source introuvable : déposer d'abord la liste officielle")
    context = ImportContext(
        jurisdictions=frozenset(session.scalars(select(m.Jurisdiction.code))),
        substances={fold(s.inn_name): s.id for s in session.scalars(select(m.Substance))},
        registered=_registered_numbers(session),
        scope=actor.jurisdictions,
    )
    result = check_rows(normalise_headers(rows, headers), context)
    created: list[tuple[ImportedRow, m.Proposal]] = []
    for row in result.accepted:
        provenance = {f: {"document_id": doc.id, "page": row.page, "zone": f"ligne {row.line}"} for f in row.sourced}
        created.append((row, create(session, actor, row.payload, provenance, origin="import")))
    record(
        session,
        actor=actor.id,
        action="import:liste",
        object_type="source_document",
        object_id=str(doc.id),
        before=None,
        after={
            "fichier": filename,
            "lignes": len(result.accepted) + len(result.errors),
            "propositions": [p.id for _, p in created],
            "erreurs": [{"ligne": e.line, "colonne": e.column, "motif": e.message} for e in result.errors],
        },
        reason=None,
    )
    return created, result.errors


def start_update(session: Session, actor: c.Actor, authorisation_id: str) -> m.Proposal:
    """Mise à jour ou revérification d'une AMM publiée : la proposition part de l'état publié ;
    les sources doivent être citées à nouveau."""
    row = session.get(m.Authorisation, authorisation_id)
    if row is None or row.publication_state != c.ProposalState.PUBLISHED.value:
        raise c.WorkflowError("not_found", "AMM inconnue ou non publiée")
    return create(session, actor, payload_from_authorisation(row), {}, authorisation_id, origin="mise à jour")


def edit(
    session: Session,
    actor: c.Actor,
    proposal_id: int,
    payload: dict[str, Any],
    provenance: dict[str, Any],
    expected_revision: int,
) -> m.Proposal:
    p = _locked(session, proposal_id)
    if p.revision != expected_revision:
        raise c.WorkflowError("stale_revision", f"La proposition a changé (révision {p.revision})")
    _check_scope(session, actor, p)
    c.check_scope(actor, payload.get("jurisdiction"))
    new_state = c.check_edit(_snapshot(p), actor)
    before_state = p.state
    corrections = [
        {"field": f.key, "proposed": f.read(p.payload), "retained": f.read(payload)}
        for f in c.CRITICAL_FIELDS
        if f.read(p.payload) != f.read(payload)
    ]
    p.payload, p.provenance = payload, provenance
    p.revision += 1
    p.state = new_state.value
    reset = before_state != c.ProposalState.PROPOSED.value
    p.first_validator = p.second_validator = None
    p.blind_entry = p.discrepancies = None
    session.flush()
    _step(session, p, actor, "modification", before_state, {"corrections": corrections, "review_reset": reset})
    return p


def submit(session: Session, actor: c.Actor, proposal_id: int) -> m.Proposal:
    p = _locked(session, proposal_id)
    _check_scope(session, actor, p)
    issues = c.publication_issues(p.payload, p.provenance)
    number = normalise_ma_number(str(p.payload.get("ma_number") or ""))
    duplicate = session.scalar(
        select(func.count())
        .select_from(m.Authorisation)
        .where(
            m.Authorisation.jurisdiction_code == p.payload.get("jurisdiction"),
            m.Authorisation.ma_number_normalized == number,
            m.Authorisation.id != (p.authorisation_id or ""),
        )
    )
    if duplicate:
        issues.append(c.Issue("ma_number", "duplicate", "Une AMM porte déjà ce numéro dans cette juridiction (RG-01)"))
    juris = session.get(m.Jurisdiction, p.payload.get("jurisdiction") or "")
    if (mismatch := c.procedure_issue(p.payload.get("procedure"), juris.kind if juris else None)) is not None:
        issues.append(mismatch)
    if p.authorisation_id:
        row = session.get(m.Authorisation, p.authorisation_id)
        if row is not None and removed_events(row, p.payload):
            issues.append(
                c.Issue(
                    "events",
                    "event_removed",
                    "Un événement publié ne se supprime pas : enregistrer un événement compensatoire",
                )
            )
    before = p.state
    p.state = c.check_submit(_snapshot(p), actor, issues).value
    _step(session, p, actor, "soumission", before)
    return p


def view_source(session: Session, actor: c.Actor, proposal_id: int, field: str) -> dict[str, Any]:
    """Affiche la référence source d'un champ et trace la consultation (préalable à sa confirmation)."""
    if field not in c.CRITICAL_KEYS:
        raise c.WorkflowError("unknown_field", f"Champ critique inconnu : {field}")
    p = session.get(m.Proposal, proposal_id)
    if p is None:
        raise c.WorkflowError("not_found", "Proposition inconnue")
    if actor.has(c.Role.TECH_ADMIN) or not actor.has(*c.CURATOR_ROLES):
        raise c.WorkflowError("forbidden", "Rôle de validation requis")
    _check_scope(session, actor, p)
    ref = p.provenance.get(field)
    if not ref:
        raise c.WorkflowError("no_source", "Aucune source citée pour ce champ")
    document = session.get(m.SourceDocument, ref["document_id"])
    if document is None:
        raise c.WorkflowError("no_source", "Document source introuvable")
    session.add(
        m.SourceView(
            proposal_id=p.id,
            revision=p.revision,
            actor=actor.id,
            field=field,
            document_id=document.id,
            page=int(ref["page"]),
        )
    )
    session.flush()
    return {
        "field": field,
        "document_id": document.id,
        "title": document.title,
        "page": int(ref["page"]),
        "zone": ref.get("zone"),
        "sha256": document.sha256,
        "media_type": document.media_type,
    }


def _viewed(session: Session, p: m.Proposal, actor: c.Actor) -> set[str]:
    """Champs dont l'acteur a affiché la page source à la révision courante."""
    return set(
        session.scalars(
            select(m.SourceView.field).where(
                m.SourceView.proposal_id == p.id,
                m.SourceView.actor == actor.id,
                m.SourceView.revision == p.revision,
            )
        )
    )


def first_validation(
    session: Session, actor: c.Actor, proposal_id: int, approve: bool, confirmed: list[str], reason: str | None
) -> m.Proposal:
    p = _locked(session, proposal_id)
    _check_scope(session, actor, p)
    viewed = _viewed(session, p, actor)
    before = p.state
    p.state = c.check_first_validation(_snapshot(p), actor, approve, confirmed, viewed, reason).value
    if approve:
        p.first_validator = actor.id
    _step(session, p, actor, "première validation" if approve else "renvoi", before, {"reason": reason})
    return p


def source_dispute(
    session: Session,
    actor: c.Actor,
    proposal_id: int,
    field: str,
    document_id: int,
    page: int,
    value: str,
    reason: str | None,
) -> m.Proposal:
    """B oppose à la source citée une autre source officielle qui la contredit : litige (EXF-VAL-03)."""
    p = _locked(session, proposal_id)
    _check_scope(session, actor, p)
    before = p.state
    new_state = c.check_source_dispute(_snapshot(p), actor, field, _viewed(session, p, actor), reason)
    cited = p.provenance.get(field) or {}
    if session.get(m.SourceDocument, document_id) is None:
        raise c.WorkflowError("no_source", "Document source introuvable")
    if (cited.get("document_id"), int(cited.get("page") or 0)) == (document_id, page):
        raise c.WorkflowError("same_source", "La source opposée doit différer de la source citée")
    reader = next(f.read for f in c.CRITICAL_FIELDS if f.key == field)
    p.state = new_state.value
    p.first_validator = actor.id  # B a ouvert le litige : il n'arbitre pas (RG-11)
    p.discrepancies = [
        {
            "field": field,
            "kind": SOURCE_DISPUTE,
            "prepared": reader(p.payload),
            "entered": value,
            "cited": {"document_id": cited.get("document_id"), "page": cited.get("page")},
            "source": {"document_id": document_id, "page": page},
        }
    ]
    _set_dispute(session, p, True)
    _step(session, p, actor, "discordance entre sources", before, {"discrepancies": [field], "reason": reason})
    return p


def blind_view(session: Session, actor: c.Actor, proposal_id: int) -> dict[str, Any]:
    p = session.get(m.Proposal, proposal_id)
    if p is None:
        raise c.WorkflowError("not_found", "Proposition inconnue")
    _check_scope(session, actor, p)
    if p.state != c.ProposalState.SECOND_REVIEW.value:
        raise c.WorkflowError("invalid_state", "Aucune ressaisie attendue à cet état")
    if actor.id in (p.prepared_by, p.first_validator):
        raise c.WorkflowError("same_person", "Le second validateur doit être une troisième personne (RG-32)")
    return c.mask_blind_fields(p.payload)


def blind_entry(session: Session, actor: c.Actor, proposal_id: int, blind: dict[str, Any], today: date) -> m.Proposal:
    p = _locked(session, proposal_id)
    _check_scope(session, actor, p)
    discrepancies = c.compare_blind_entry(p.payload, blind)
    before = p.state
    new_state = c.check_blind_entry(_snapshot(p), actor, discrepancies)
    p.second_validator = actor.id
    p.blind_entry = blind
    p.discrepancies = [{"field": d.field, "prepared": d.prepared, "entered": d.entered} for d in discrepancies]
    if new_state is c.ProposalState.PUBLISHED:
        _publish(session, p, today)
    else:
        p.state = new_state.value
        _set_dispute(session, p, True)
    _step(
        session,
        p,
        actor,
        "seconde validation",
        before,
        {"discrepancies": [d.field for d in discrepancies]},
    )
    return p


def arbitrate(
    session: Session,
    actor: c.Actor,
    proposal_id: int,
    decision: c.ArbitrationDecision,
    reason: str | None,
    today: date,
) -> m.Proposal:
    p = _locked(session, proposal_id)
    _check_scope(session, actor, p)
    before = p.state
    new_state = c.check_arbitration(_snapshot(p), actor, decision, reason)
    p.arbiter, p.arbitration_decision, p.arbitration_reason = actor.id, decision.value, reason
    if decision is c.ArbitrationDecision.KEEP_BLIND:
        fields = [d["field"] for d in p.discrepancies or []]
        p.payload = c.apply_blind_values(p.payload, p.blind_entry or {}, fields)
    if new_state is c.ProposalState.PUBLISHED:
        _publish(session, p, today)
    else:
        p.state = new_state.value
        _set_dispute(session, p, False)
    if new_state in (c.ProposalState.FIRST_REVIEW, c.ProposalState.PROPOSED):
        # Le circuit reprend : la validation reste à faire en entier ; décision et motif restent au journal.
        p.first_validator = p.second_validator = p.arbiter = None
        p.blind_entry = p.discrepancies = p.arbitration_decision = p.arbitration_reason = None
    _step(session, p, actor, "arbitrage", before, {"decision": decision.value, "reason": reason})
    return p


def _publish(session: Session, p: m.Proposal, today: date) -> None:
    issues = c.publication_issues(p.payload, p.provenance)
    if issues:  # garde-fou : la soumission a déjà contrôlé, mais un arbitrage a pu changer les valeurs
        raise c.WorkflowError("incomplete", " ; ".join(i.message for i in issues))
    publish(session, p, today)
    p.state = c.ProposalState.PUBLISHED.value
    session.flush()
