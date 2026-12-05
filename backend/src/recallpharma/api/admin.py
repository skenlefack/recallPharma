"""Administration : tableau de bord, comptes et rôles, alertes, AMM, paramètres, signalements du Copilot, journal.

Accès : administrateurs fonctionnel et technique, auditeur (lecture seule). Les alertes sont proposées par le
responsable réglementaire et contrôlées par un second validateur (EXF-ALR-01). Chaque écriture est tracée dans le
journal chaîné (RG-33).
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from recallpharma.admin.directory import Directory, DirectoryError, get_directory, temporary_password
from recallpharma.api.auth import ROLE_SLUGS
from recallpharma.api.curation import DB, ActorDep, today
from recallpharma.api.problems import Problem
from recallpharma.api.registry import _assess, parameters
from recallpharma.db import models as m
from recallpharma.db.alerts import next_alert_id
from recallpharma.db.audit import record, verify_chain
from recallpharma.db.parameters import approved_changes
from recallpharma.domain import alerts as al
from recallpharma.domain import curation as c
from recallpharma.domain import parameters as prm
from recallpharma.domain.parameters import ChangeState

router = APIRouter(prefix="/v1/admin", tags=["administration"])

FUNCTIONAL = "Administrateur fonctionnel"
TECHNICAL = "Administrateur technique"
AUDITOR = "Auditeur"
PHARMACOVIGILANCE = "Évaluateur de pharmacovigilance"

READERS = {FUNCTIONAL, TECHNICAL, AUDITOR, PHARMACOVIGILANCE}
ACCOUNT_MANAGERS = {FUNCTIONAL, TECHNICAL}
#: Lecture des alertes, publiées ou non : administration et circuit de validation.
ALERT_READERS = READERS | {r.value for r in c.CURATOR_ROLES}

DirectoryDep = Annotated[Directory, Depends(get_directory)]


def _require(actor: c.Actor, allowed: set[str]) -> None:
    if not actor.roles & allowed:
        raise Problem(403, "forbidden", "Rôle insuffisant pour cette action d'administration")


# --- Tableau de bord ---------------------------------------------------------------------------------


class Overview(BaseModel):
    authorisations: dict[str, int]  # par état de publication
    statuses: dict[str, int]  # AMM publiées, par statut réglementaire à la date de référence
    by_jurisdiction: dict[str, int]  # AMM publiées par juridiction
    proposals: dict[str, int]  # propositions en cours, par état
    alerts_open: dict[str, int]  # alertes non closes, par niveau
    alerts_closed: int
    documents: int
    accounts: dict[str, int]  # comptes actifs par rôle
    accounts_inactive: int
    copilot: dict[str, int]
    audit_last_7_days: int
    audit_chain_intact: bool
    as_of: date
    permissions: list[str]


def _counts(rows: Any) -> dict[str, int]:
    return {str(k): int(v) for k, v in rows}


@router.get("/overview", response_model=Overview)
def overview(db: DB, actor: ActorDep) -> Overview:
    _require(actor, READERS)
    day = today()
    published = list(db.scalars(select(m.Authorisation).where(m.Authorisation.publication_state == "publiée")))
    statuses: dict[str, int] = {}
    params = parameters(db, day)
    for row in published:
        status = _assess(row, day, params=params).status
        statuses[status] = statuses.get(status, 0) + 1
    accounts: dict[str, int] = {}
    for a in db.scalars(select(m.Account).where(m.Account.active)):
        for r in a.roles:
            accounts[r] = accounts.get(r, 0) + 1
    since = datetime.now(UTC) - timedelta(days=30)
    feedback = _counts(db.execute(select(m.CopilotFeedback.rating, func.count()).group_by(m.CopilotFeedback.rating)))
    permissions = []
    if actor.roles & ACCOUNT_MANAGERS:
        permissions.append("comptes")
    if FUNCTIONAL in actor.roles:
        permissions.append("parametres")
    return Overview(
        authorisations=_counts(
            db.execute(
                select(m.Authorisation.publication_state, func.count()).group_by(m.Authorisation.publication_state)
            )
        ),
        statuses=statuses,
        by_jurisdiction=_counts(
            db.execute(
                select(m.Authorisation.jurisdiction_code, func.count())
                .where(m.Authorisation.publication_state == "publiée")
                .group_by(m.Authorisation.jurisdiction_code)
            )
        ),
        proposals=_counts(
            db.execute(
                select(m.Proposal.state, func.count())
                .where(m.Proposal.state.notin_(["publiée", "archivée"]))
                .group_by(m.Proposal.state)
            )
        ),
        alerts_open=_counts(
            db.execute(
                select(m.SafetyNotice.level, func.count())
                .where(m.SafetyNotice.closed_at.is_(None), m.SafetyNotice.state == al.AlertState.PUBLISHED.value)
                .group_by(m.SafetyNotice.level)
            )
        ),
        alerts_closed=db.scalar(select(func.count()).where(m.SafetyNotice.closed_at.is_not(None))) or 0,
        documents=db.scalar(select(func.count(m.SourceDocument.id))) or 0,
        accounts=accounts,
        accounts_inactive=db.scalar(select(func.count()).where(m.Account.active.is_(False))) or 0,
        copilot={
            "conversations": db.scalar(select(func.count(m.CopilotConversation.id))) or 0,
            "questions_30j": db.scalar(
                select(func.count())
                .where(m.CopilotMessage.role == "utilisateur")
                .where(m.CopilotMessage.known_at >= since)
            )
            or 0,
            "utile": feedback.get("utile", 0),
            "erreurs": feedback.get("erreur signalée", 0),
        },
        audit_last_7_days=db.scalar(
            select(func.count()).where(m.AuditEvent.created_at >= datetime.now(UTC) - timedelta(days=7))
        )
        or 0,
        audit_chain_intact=verify_chain(db) is None,
        as_of=day,
        permissions=permissions,
    )


# --- Comptes -----------------------------------------------------------------------------------------


class AccountOut(BaseModel):
    id: str
    login: str
    display_name: str
    roles: list[str]
    jurisdictions: list[str] = []  # périmètre d'écriture (CT-ADM-01) ; vide = toutes les juridictions
    active: bool
    mfa_enabled: bool = False


class AccountIn(BaseModel):
    login: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    display_name: str = Field(min_length=2, max_length=120)
    roles: list[str] = Field(min_length=1)
    jurisdictions: list[str] = Field([], max_length=20)
    reason: str | None = Field(None, max_length=500)


# RG-33 : toute modification d'un compte existant est motivée ; le motif est inscrit au journal.
Reason = Annotated[str, Field(min_length=5, max_length=500, description="Motif, inscrit au journal (RG-33)")]


class ReasonIn(BaseModel):
    reason: Reason


class RolesIn(ReasonIn):
    roles: list[str] = Field(min_length=1)


class ScopeIn(ReasonIn):
    jurisdictions: list[str] = Field(max_length=20, description="Juridictions couvertes ; liste vide = toutes")


class ActiveIn(ReasonIn):
    active: bool


class CreatedAccount(AccountOut):
    temporary_password: str  # affiché une seule fois


class PasswordOut(BaseModel):
    temporary_password: str


def _account_out(a: m.Account, mfa: set[str] | None = None) -> AccountOut:
    return AccountOut(
        id=a.id,
        login=a.login,
        display_name=a.display_name,
        roles=sorted(a.roles),
        jurisdictions=sorted(a.jurisdictions),
        active=a.active,
        mfa_enabled=a.id in (mfa or set()),
    )


def _mfa_enabled(db: DB) -> set[str]:
    return set(db.scalars(select(m.AccountMfa.account_id).where(m.AccountMfa.enabled_at.is_not(None))))


def _check_roles(roles: list[str]) -> list[str]:
    unknown = [r for r in roles if r not in ROLE_SLUGS.values()]
    if unknown:
        raise Problem(422, "validation", f"Rôle inconnu : {', '.join(unknown)}")
    return sorted(set(roles))


def _check_jurisdictions(db: DB, codes: list[str]) -> list[str]:
    unknown = sorted(set(codes) - set(db.scalars(select(m.Jurisdiction.code))))
    if unknown:
        raise Problem(422, "validation", f"Juridiction inconnue : {', '.join(unknown)}")
    return sorted(set(codes))


def _account(db: DB, account_id: str) -> m.Account:
    account = db.get(m.Account, account_id)
    if account is None:
        raise Problem(404, "not_found", "Compte inconnu")
    return account


def _directory(call: Any, *args: Any) -> None:
    try:
        call(*args)
    except DirectoryError as exc:
        raise Problem(409, "directory", str(exc)) from exc


@router.get("/roles", response_model=list[str])
def roles(actor: ActorDep) -> list[str]:
    _require(actor, READERS)
    return list(ROLE_SLUGS.values())


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: DB, actor: ActorDep) -> list[AccountOut]:
    _require(actor, READERS)
    mfa = _mfa_enabled(db)
    return [_account_out(a, mfa) for a in db.scalars(select(m.Account).order_by(m.Account.id))]


@router.post("/accounts", response_model=CreatedAccount, status_code=201)
def create_account(db: DB, actor: ActorDep, directory: DirectoryDep, body: AccountIn) -> CreatedAccount:
    _require(actor, ACCOUNT_MANAGERS)
    login = str(body.login).lower()
    if db.scalar(select(m.Account).where(m.Account.login == login)) is not None:
        raise Problem(409, "exists", "Un compte existe déjà avec cette adresse")
    roles = _check_roles(body.roles)
    scope = _check_jurisdictions(db, body.jurisdictions)
    numbers = [int(i.split("-")[1]) for i in db.scalars(select(m.Account.id)) if i.startswith("cpt-")]
    account = m.Account(
        id=f"cpt-{max(numbers, default=0) + 1:02d}",
        login=login,
        display_name=body.display_name,
        roles=roles,
        jurisdictions=scope,
    )
    password = temporary_password()
    _directory(directory.create_user, login, body.display_name, roles, password)
    db.add(account)
    db.flush()
    record(
        db,
        actor=actor.id,
        action="account.created",
        object_type="account",
        object_id=account.id,
        after={"login": login, "roles": roles, "jurisdictions": scope},
        reason=body.reason,
    )
    return CreatedAccount(**_account_out(account).model_dump(), temporary_password=password)


@router.put("/accounts/{account_id}/roles", response_model=AccountOut)
def set_roles(db: DB, actor: ActorDep, directory: DirectoryDep, account_id: str, body: RolesIn) -> AccountOut:
    _require(actor, ACCOUNT_MANAGERS)
    account = _account(db, account_id)
    roles = _check_roles(body.roles)
    if account.id == actor.id and not set(roles) & ACCOUNT_MANAGERS:
        raise Problem(409, "self", "Impossible de retirer son propre rôle d'administrateur")
    _directory(directory.set_roles, account.login, roles)
    record(
        db,
        actor=actor.id,
        action="account.roles_changed",
        object_type="account",
        object_id=account.id,
        before={"roles": sorted(account.roles)},
        after={"roles": roles},
        reason=body.reason,
    )
    account.roles = roles
    return _account_out(account)


@router.put("/accounts/{account_id}/jurisdictions", response_model=AccountOut)
def set_jurisdictions(db: DB, actor: ActorDep, account_id: str, body: ScopeIn) -> AccountOut:
    """Périmètre d'écriture (CT-ADM-01), tenu par RecallPharma : l'annuaire ne porte que l'identité et les rôles."""
    _require(actor, ACCOUNT_MANAGERS)
    account = _account(db, account_id)
    scope = _check_jurisdictions(db, body.jurisdictions)
    record(
        db,
        actor=actor.id,
        action="account.scope_changed",
        object_type="account",
        object_id=account.id,
        before={"jurisdictions": sorted(account.jurisdictions)},
        after={"jurisdictions": scope},
        reason=body.reason,
    )
    account.jurisdictions = scope
    return _account_out(account, _mfa_enabled(db))


@router.post("/accounts/{account_id}/active", response_model=AccountOut)
def set_active(db: DB, actor: ActorDep, directory: DirectoryDep, account_id: str, body: ActiveIn) -> AccountOut:
    _require(actor, ACCOUNT_MANAGERS)
    account = _account(db, account_id)
    if account.id == actor.id and not body.active:
        raise Problem(409, "self", "Impossible de désactiver son propre compte")
    _directory(directory.set_enabled, account.login, body.active)
    record(
        db,
        actor=actor.id,
        action="account.activated" if body.active else "account.deactivated",
        object_type="account",
        object_id=account.id,
        before={"active": account.active},
        after={"active": body.active},
        reason=body.reason,
    )
    account.active = body.active
    return _account_out(account)


@router.post("/accounts/{account_id}/password-reset", response_model=PasswordOut)
def reset_password(db: DB, actor: ActorDep, directory: DirectoryDep, account_id: str, body: ReasonIn) -> PasswordOut:
    _require(actor, ACCOUNT_MANAGERS)
    account = _account(db, account_id)
    password = temporary_password()
    _directory(directory.reset_password, account.login, password)
    record(
        db,
        actor=actor.id,
        action="account.password_reset",
        object_type="account",
        object_id=account.id,
        reason=body.reason,
    )
    return PasswordOut(temporary_password=password)


@router.post("/accounts/{account_id}/mfa-reset", response_model=AccountOut)
def reset_mfa(db: DB, actor: ActorDep, account_id: str, body: ReasonIn) -> AccountOut:
    """Téléphone perdu : la double authentification est retirée, l'utilisateur la réactive à la connexion suivante."""
    _require(actor, ACCOUNT_MANAGERS)
    account = _account(db, account_id)
    row = db.get(m.AccountMfa, account.id)
    if row is None:
        raise Problem(409, "mfa_disabled", "Double authentification non activée pour ce compte")
    db.delete(row)
    record(
        db,
        actor=actor.id,
        action="mfa.reset",
        object_type="account",
        object_id=account.id,
        before={"mfa_enabled": True},
        after={"mfa_enabled": False},
        reason=body.reason,
    )
    return _account_out(account)


# --- AMM ---------------------------------------------------------------------------------------------


class AuthorisationRow(BaseModel):
    id: str
    ma_number: str
    jurisdiction: str
    product: str
    holder: str
    publication_state: str
    status: str | None  # statut réglementaire, pour les AMM publiées
    last_verified_at: date
    dispute_open: bool


@router.get("/authorisations", response_model=list[AuthorisationRow])
def list_authorisations(
    db: DB,
    actor: ActorDep,
    state: str | None = None,
    jurisdiction: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[AuthorisationRow]:
    _require(actor, READERS)
    stmt = select(m.Authorisation).join(m.Product).order_by(m.Authorisation.jurisdiction_code, m.Authorisation.id)
    if state:
        stmt = stmt.where(m.Authorisation.publication_state == state)
    if jurisdiction:
        stmt = stmt.where(m.Authorisation.jurisdiction_code == jurisdiction)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            func.lower(m.Product.name).like(like)
            | func.lower(m.Product.designation).like(like)
            | func.lower(m.Authorisation.ma_number).like(like)
            | func.lower(m.Authorisation.holder).like(like)
        )
    day = today()
    params = parameters(db, day)
    return [
        AuthorisationRow(
            id=a.id,
            ma_number=a.ma_number,
            jurisdiction=a.jurisdiction_code,
            product=f"{a.product.name} — {a.product.designation}",
            holder=a.holder,
            publication_state=a.publication_state,
            status=_assess(a, day, params=params).status if a.publication_state == "publiée" else None,
            last_verified_at=a.last_verified_at,
            dispute_open=a.dispute_open,
        )
        for a in db.scalars(stmt).unique()
    ]


# --- Alertes -----------------------------------------------------------------------------------------


class AlertIn(BaseModel):
    type: Literal[
        "suspension d'AMM",
        "retrait d'AMM",
        "rappel de lot",
        "produit signalé falsifié ou sous-norme",
        "information de sécurité",
    ]
    level: Literal["rouge", "orange", "gris"]
    jurisdictions: list[str] = Field(min_length=1)
    authorisation_ids: list[str] = []
    batch_numbers: list[str] = []
    unlisted_product: str | None = None
    text: str = Field(min_length=10, max_length=2000)
    published_at: date | None = None
    reason: str | None = Field(None, max_length=500)


class AlertControlIn(BaseModel):
    approve: bool
    reason: str | None = Field(None, max_length=500)


class CloseIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
    closed_at: date | None = None


class AlertRow(BaseModel):
    id: str
    type: str
    level: str
    jurisdictions: list[str]
    authorisation_ids: list[str]
    batch_numbers: list[str]
    unlisted_product: str | None
    published_at: date
    closed_at: date | None
    text: str
    state: str
    proposed_by: str | None
    checked_by: str | None
    check_reason: str | None


def _alert_row(a: m.SafetyNotice) -> AlertRow:
    return AlertRow(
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
        state=a.state,
        proposed_by=a.proposed_by,
        checked_by=a.checked_by,
        check_reason=a.check_reason,
    )


@router.get("/alerts", response_model=list[AlertRow])
def list_admin_alerts(db: DB, actor: ActorDep, state: str | None = None) -> list[AlertRow]:
    """Toutes les alertes, y compris celles qui attendent leur contrôle ou ont été rejetées."""
    _require(actor, ALERT_READERS)
    stmt = select(m.SafetyNotice).order_by(m.SafetyNotice.published_at.desc(), m.SafetyNotice.id.desc())
    if state:
        stmt = stmt.where(m.SafetyNotice.state == state)
    return [_alert_row(a) for a in db.scalars(stmt)]


@router.post("/alerts", response_model=AlertRow, status_code=201)
def create_alert(db: DB, actor: ActorDep, body: AlertIn) -> AlertRow:
    """Le responsable réglementaire propose ; l'alerte attend le contrôle d'une seconde personne (CT-ALR-01)."""
    state = al.check_alert_proposal(actor)
    known = set(db.scalars(select(m.Jurisdiction.code)))
    if not set(body.jurisdictions) <= known:
        raise Problem(422, "validation", "Juridiction inconnue")
    c.check_scope(actor, *body.jurisdictions)
    for ma in body.authorisation_ids:
        if db.get(m.Authorisation, ma) is None:
            raise Problem(422, "validation", f"AMM inconnue : {ma}")
    alert = m.SafetyNotice(
        id=next_alert_id(db),
        type=body.type,
        level=body.level,
        jurisdictions=sorted(set(body.jurisdictions)),
        authorisation_ids=body.authorisation_ids,
        batch_numbers=body.batch_numbers,
        unlisted_product=body.unlisted_product or None,
        published_at=body.published_at or today(),
        text=body.text,
        state=state.value,
        proposed_by=actor.id,
    )
    db.add(alert)
    db.flush()
    record(
        db,
        actor=actor.id,
        action="alert.proposed",
        object_type="alert",
        object_id=alert.id,
        after=_alert_row(alert).model_dump(mode="json"),
        reason=body.reason,
    )
    return _alert_row(alert)


@router.post("/alerts/{alert_id}/control", response_model=AlertRow)
def control_alert(db: DB, actor: ActorDep, alert_id: str, body: AlertControlIn) -> AlertRow:
    """Une seconde personne du circuit publie l'alerte, ou la rejette avec motif ; elle paraît au plus tôt le jour du
    contrôle."""
    alert = db.get(m.SafetyNotice, alert_id, with_for_update=True)
    if alert is None:
        raise Problem(404, "not_found", "Alerte inconnue")
    state = al.check_alert_control(actor, al.AlertState(alert.state), alert.proposed_by, body.approve, body.reason)
    c.check_scope(actor, *alert.jurisdictions)
    alert.state, alert.checked_by, alert.check_reason = state.value, actor.id, body.reason
    if state is al.AlertState.PUBLISHED:
        alert.published_at = max(alert.published_at, today())
    record(
        db,
        actor=actor.id,
        action="alert.published" if state is al.AlertState.PUBLISHED else "alert.rejected",
        object_type="alert",
        object_id=alert.id,
        before={"state": al.AlertState.PENDING.value},
        after={"state": alert.state, "published_at": alert.published_at.isoformat(), "proposed_by": alert.proposed_by},
        reason=body.reason,
    )
    return _alert_row(alert)


@router.post("/alerts/{alert_id}/close", response_model=AlertRow)
def close_alert(db: DB, actor: ActorDep, alert_id: str, body: CloseIn) -> AlertRow:
    al.check_alert_closing(actor)
    alert = db.get(m.SafetyNotice, alert_id)
    if alert is None:
        raise Problem(404, "not_found", "Alerte inconnue")
    if alert.state != al.AlertState.PUBLISHED.value:
        raise Problem(409, "invalid_state", "Seule une alerte publiée se clôt")
    if alert.closed_at is not None:
        raise Problem(409, "closed", "Alerte déjà close")
    c.check_scope(actor, *alert.jurisdictions)
    alert.closed_at = body.closed_at or today()
    record(
        db,
        actor=actor.id,
        action="alert.closed",
        object_type="alert",
        object_id=alert.id,
        before={"closed_at": None},
        after={"closed_at": alert.closed_at.isoformat()},
        reason=body.reason,
    )
    return _alert_row(alert)


# --- Paramètres (EXF-ADM-04, CU-37) -------------------------------------------------------------------


class ParameterChangeOut(BaseModel):
    id: int
    key: str
    jurisdiction: str | None
    value: int | str | list[str]
    effective_from: date
    reason: str
    state: str
    proposed_by: str
    proposed_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_reason: str | None


class ParameterValueOut(BaseModel):
    jurisdiction: str | None  # None : paramètre commun à toutes les juridictions
    value: int | str | list[str]  # en vigueur à la date demandée ; années : 0 = illimitée
    is_default: bool


class ParameterOut(BaseModel):
    key: str
    label: str
    rule: str
    kind: str
    default: int | str | None  # None : valeur chargée avec chaque juridiction
    per_jurisdiction: bool
    minimum: int | None
    maximum: int | None
    values: list[ParameterValueOut]


class ParametersOut(BaseModel):
    as_of: date
    parameters: list[ParameterOut]
    changes: list[ParameterChangeOut]  # toutes les versions, la plus récente d'abord


class ParameterChangeIn(BaseModel):
    key: str
    jurisdiction: str | None = None
    value: int | str | list[str]
    effective_from: date
    reason: str = Field(min_length=5, max_length=500)


class DecisionIn(BaseModel):
    approve: bool
    reason: str | None = Field(None, max_length=500)


def _change_out(ch: m.ParameterChange) -> ParameterChangeOut:
    return ParameterChangeOut.model_validate(ch, from_attributes=True)


def _loaded(row: m.Jurisdiction, key: str) -> int | list[str]:
    if key == "validity_years":
        return row.validity_years or 0
    return sorted(row.banned_substances)


@router.get("/parameters", response_model=ParametersOut)
def list_parameters(db: DB, actor: ActorDep, as_of: date | None = None) -> ParametersOut:
    _require(actor, READERS)
    day = as_of or today()
    changes = approved_changes(db)
    rows = {j.code: j for j in db.scalars(select(m.Jurisdiction).order_by(m.Jurisdiction.code))}
    out = []
    for d in prm.PARAMETERS:
        scopes: list[str | None] = list(rows) if d.per_jurisdiction else [None]
        values = []
        for j in scopes:
            v = prm.value_at(changes, d.key, j, day)
            if v is None and j is not None:  # aucune version : la valeur chargée avec la juridiction
                v = _loaded(rows[j], d.key)
                values.append(ParameterValueOut(jurisdiction=j, value=v, is_default=True))
                continue
            values.append(ParameterValueOut(jurisdiction=j, value=v, is_default=v == d.default))
        out.append(
            ParameterOut(
                key=d.key,
                label=d.label,
                rule=d.rule,
                kind=d.kind,
                default=d.default,
                per_jurisdiction=d.per_jurisdiction,
                minimum=d.minimum or None,
                maximum=d.maximum or None,
                values=values,
            )
        )
    history = db.scalars(select(m.ParameterChange).order_by(m.ParameterChange.id.desc()).limit(200))
    return ParametersOut(as_of=day, parameters=out, changes=[_change_out(ch) for ch in history])


@router.post("/parameters/changes", response_model=ParameterChangeOut, status_code=201)
def propose_change(db: DB, actor: ActorDep, body: ParameterChangeIn) -> ParameterChangeOut:
    """Nouvelle version d'un paramètre, sans effet avant l'approbation d'un second administrateur fonctionnel."""
    if body.jurisdiction is not None and db.get(m.Jurisdiction, body.jurisdiction) is None:
        raise Problem(422, "validation", "Juridiction inconnue")
    known = set(db.scalars(select(m.Substance.inn_name))) if body.key == "banned_substances" else set()
    value = prm.check_proposal(actor, body.key, body.jurisdiction, body.value, body.effective_from, today(), known)
    ch = m.ParameterChange(
        key=body.key,
        jurisdiction=body.jurisdiction,
        value=value,
        effective_from=body.effective_from,
        reason=body.reason,
        state=ChangeState.PENDING.value,
        proposed_by=actor.id,
    )
    db.add(ch)
    db.flush()
    record(
        db,
        actor=actor.id,
        action="parameter.proposed",
        object_type="parameter",
        object_id=f"{ch.key}@{ch.jurisdiction or '*'}#{ch.id}",
        after={"value": value, "effective_from": ch.effective_from.isoformat()},
        reason=body.reason,
    )
    db.refresh(ch)
    return _change_out(ch)


@router.post("/parameters/changes/{change_id}/decision", response_model=ParameterChangeOut)
def decide_change(db: DB, actor: ActorDep, change_id: int, body: DecisionIn) -> ParameterChangeOut:
    ch = db.scalars(select(m.ParameterChange).where(m.ParameterChange.id == change_id).with_for_update()).one_or_none()
    if ch is None:
        raise Problem(404, "not_found", "Changement inconnu")
    state = prm.check_decision(actor, ChangeState(ch.state), ch.proposed_by, ch.jurisdiction, body.approve, body.reason)
    before = prm.value_at(approved_changes(db), ch.key, ch.jurisdiction, ch.effective_from)
    ch.state, ch.decided_by, ch.decided_at, ch.decision_reason = state.value, actor.id, datetime.now(UTC), body.reason
    record(
        db,
        actor=actor.id,
        action="parameter.approved" if body.approve else "parameter.rejected",
        object_type="parameter",
        object_id=f"{ch.key}@{ch.jurisdiction or '*'}#{ch.id}",
        before={"value": before},
        after={"value": ch.value, "effective_from": ch.effective_from.isoformat(), "state": state.value},
        reason=body.reason,
    )
    db.flush()
    return _change_out(ch)


# --- Copilot -----------------------------------------------------------------------------------------


class FeedbackRow(BaseModel):
    message_id: str
    rating: str
    comment: str | None
    given_at: datetime
    account_id: str
    question: str | None
    answer: str
    model_id: str | None


@router.get("/copilot/feedback", response_model=list[FeedbackRow])
def copilot_feedback(db: DB, actor: ActorDep) -> list[FeedbackRow]:
    _require(actor, READERS)
    rows = db.execute(
        select(m.CopilotFeedback, m.CopilotMessage, m.CopilotConversation)
        .join(m.CopilotMessage, m.CopilotMessage.id == m.CopilotFeedback.message_id)
        .join(m.CopilotConversation, m.CopilotConversation.id == m.CopilotMessage.conversation_id)
        .order_by(m.CopilotFeedback.given_at.desc())
        .limit(200)
    ).all()
    out = []
    for fb, msg, conv in rows:
        question = db.scalar(
            select(m.CopilotMessage.content)
            .where(m.CopilotMessage.conversation_id == conv.id)
            .where(m.CopilotMessage.role == "utilisateur")
            .where(m.CopilotMessage.known_at <= msg.known_at)
            .order_by(m.CopilotMessage.known_at.desc())
            .limit(1)
        )
        out.append(
            FeedbackRow(
                message_id=str(msg.id),
                rating=fb.rating,
                comment=fb.comment,
                given_at=fb.given_at,
                account_id=conv.account_id,
                question=question,
                answer=msg.content,
                model_id=msg.model_id,
            )
        )
    return out


# --- Journal d'audit ---------------------------------------------------------------------------------


class AuditRow(BaseModel):
    seq: int
    actor: str
    action: str
    object_type: str
    object_id: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    created_at: datetime


class AuditPage(BaseModel):
    events: list[AuditRow]
    next_before: int | None  # pagination : passer ce numéro en `before`


def _audit_filters(
    stmt: Any,
    object_type: str | None,
    object_id: str | None,
    who: str | None,
    since: date | None,
    until: date | None,
) -> Any:
    """Recherche par objet, auteur et période (EXF-ADM-03) ; les bornes de dates sont incluses, en UTC."""
    if object_type:
        stmt = stmt.where(m.AuditEvent.object_type == object_type)
    if object_id:
        stmt = stmt.where(m.AuditEvent.object_id == object_id)
    if who:
        stmt = stmt.where(m.AuditEvent.actor == who)
    if since:
        stmt = stmt.where(m.AuditEvent.created_at >= datetime.combine(since, time(), UTC))
    if until:
        stmt = stmt.where(m.AuditEvent.created_at < datetime.combine(until + timedelta(days=1), time(), UTC))
    return stmt


def _audit_row(e: m.AuditEvent) -> AuditRow:
    return AuditRow(
        seq=e.seq,
        actor=e.actor,
        action=e.action,
        object_type=e.object_type,
        object_id=e.object_id,
        before=e.before,
        after=e.after,
        reason=e.reason,
        created_at=e.created_at,
    )


@router.get("/audit", response_model=AuditPage)
def audit(
    db: DB,
    actor: ActorDep,
    before: int | None = None,
    object_type: str | None = None,
    object_id: str | None = None,
    who: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    _require(actor, READERS)
    stmt = select(m.AuditEvent).order_by(m.AuditEvent.seq.desc()).limit(limit + 1)
    if before is not None:
        stmt = stmt.where(m.AuditEvent.seq < before)
    rows = list(db.scalars(_audit_filters(stmt, object_type, object_id, who, since, until)))
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(events=[_audit_row(e) for e in rows], next_before=rows[-1].seq if more and rows else None)


AUDIT_COLUMNS = ["seq", "created_at", "actor", "action", "object_type", "object_id", "before", "after", "reason"]


@router.get("/audit/export", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def audit_export(
    db: DB,
    actor: ActorDep,
    object_type: str | None = None,
    object_id: str | None = None,
    who: str | None = None,
    since: date | None = None,
    until: date | None = None,
) -> Response:
    """Export CSV (EXF-ADM-03), avec les empreintes : le contrôle de la chaîne peut être refait hors de l'outil."""
    _require(actor, READERS)
    stmt = _audit_filters(select(m.AuditEvent).order_by(m.AuditEvent.seq), object_type, object_id, who, since, until)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([*AUDIT_COLUMNS, "prev_hash", "hash"])
    for e in db.scalars(stmt):
        row = _audit_row(e).model_dump(mode="json")
        writer.writerow(
            [
                json.dumps(row[k], ensure_ascii=False) if k in ("before", "after") and row[k] else row[k] or ""
                for k in AUDIT_COLUMNS
            ]
            + [e.prev_hash, e.hash]
        )
    return Response(
        "\ufeff" + out.getvalue(),  # BOM : accents lus correctement par les tableurs
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="journal-audit-{today().isoformat()}.csv"'},
    )


class IntegrityOut(BaseModel):
    intact: bool
    events: int
    first_broken_seq: int | None  # premier maillon dont le contenu ou le chaînage ne correspond plus à son empreinte
    checked_at: datetime


@router.get("/audit/integrity", response_model=IntegrityOut)
def audit_integrity(db: DB, actor: ActorDep) -> IntegrityOut:
    """Contrôle de la chaîne (ENF-SEC-03) : chaque empreinte est recalculée depuis le premier maillon."""
    _require(actor, READERS)
    broken = verify_chain(db)
    return IntegrityOut(
        intact=broken is None,
        events=db.scalar(select(func.count()).select_from(m.AuditEvent)) or 0,
        first_broken_seq=broken,
        checked_at=datetime.now(UTC),
    )
