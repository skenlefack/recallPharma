"""Publication des alertes sous double contrôle (D3, EXF-ALR-01, CT-ALR-01).

Le responsable réglementaire propose l'alerte ; une seconde personne du circuit de validation (validateur ou autre
responsable réglementaire) la contrôle avant qu'elle ne paraisse. Un validateur seul ne publie rien. Les alertes nées
du cycle de vie d'une AMM (suspension, retrait) suivent la publication doublement validée de la fiche.
"""

from __future__ import annotations

from enum import StrEnum

from recallpharma.domain.curation import CURATOR_ROLES, Actor, Role, WorkflowError


class AlertState(StrEnum):
    PENDING = "en attente de contrôle"
    PUBLISHED = "publiée"
    REJECTED = "rejetée"


def _no_tech_admin(actor: Actor) -> None:
    if actor.has(Role.TECH_ADMIN):
        raise WorkflowError("tech_admin_cannot_validate", "Un administrateur technique ne publie aucune alerte (RG-32)")


def check_alert_proposal(actor: Actor) -> AlertState:
    _no_tech_admin(actor)
    if not actor.has(Role.REGULATORY_LEAD):
        raise WorkflowError("forbidden", "Proposer une alerte est réservé au responsable réglementaire (D3)")
    return AlertState.PENDING


def check_alert_control(
    actor: Actor, state: AlertState, proposed_by: str | None, approve: bool, reason: str | None
) -> AlertState:
    _no_tech_admin(actor)
    if not actor.has(*CURATOR_ROLES):
        raise WorkflowError(
            "forbidden", "Le contrôle d'une alerte revient à un validateur ou un responsable réglementaire"
        )
    if state is not AlertState.PENDING:
        raise WorkflowError("invalid_state", f"Alerte {state} : aucun contrôle attendu")
    if actor.id == proposed_by:
        raise WorkflowError("same_person", "L'auteur d'une alerte ne la contrôle pas : une seconde personne le fait")
    if not approve and not (reason and reason.strip()):
        raise WorkflowError("reason_required", "Un rejet d'alerte doit être motivé")
    return AlertState.PUBLISHED if approve else AlertState.REJECTED


def check_alert_closing(actor: Actor) -> None:
    _no_tech_admin(actor)
    if not actor.has(Role.REGULATORY_LEAD):
        raise WorkflowError("forbidden", "Clore une alerte est réservé au responsable réglementaire (D3)")
