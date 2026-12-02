"""Documents sources : citation par une fiche publiée (CT-RCH-03, fraîcheur du D11)."""

from __future__ import annotations

from sqlalchemy import func, literal, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from recallpharma.db import models as m
from recallpharma.domain.curation import ProposalState


def cited_by_published(db: Session, document_id: int) -> bool:
    """Un document s'ouvre au public s'il est la source d'une fiche publiée : AMM, donnée citée, rubrique de RCP."""
    published = m.Authorisation.publication_state == ProposalState.PUBLISHED.value
    if db.scalar(select(func.count()).where(published, m.Authorisation.source_document_id == document_id)):
        return True
    in_provenance = func.jsonb_path_exists(
        m.Proposal.provenance,
        literal_column("'$.*.document_id ? (@ == $d)'::jsonpath"),
        literal({"d": document_id}, JSONB),
    )
    if db.scalar(select(func.count()).where(m.Proposal.state == ProposalState.PUBLISHED.value, in_provenance)):
        return True
    return bool(
        db.scalar(
            select(func.count())
            .select_from(m.SpcSection)
            .join(m.SpcVersion, m.SpcVersion.id == m.SpcSection.spc_version_id)
            .join(m.Authorisation, m.Authorisation.id == m.SpcVersion.authorisation_id)
            .where(published, m.SpcSection.source_document_id == document_id)
        )
    )
