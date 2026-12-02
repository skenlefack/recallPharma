"""Versions de RCP datées : date d'effet et instant d'enregistrement (RG-08, CT-REF-05).

Revision ID: a3d6f0b81c42
Revises: f2c8d1e94b37
Create Date: 2026-12-02 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3d6f0b81c42"
down_revision: str | Sequence[str] | None = "f2c8d1e94b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("spc_version", sa.Column("valid_from", sa.Date(), nullable=True), schema="reg")
    op.add_column(
        "spc_version",
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        schema="reg",
    )
    # Première version : valable et connue depuis l'octroi, comme l'historique des attributs. Les suivantes : depuis
    # la dernière action sur la proposition qui les a publiées.
    op.execute(
        """
        WITH dated AS (
          SELECT v.id,
                 v.id = min(v.id) OVER (PARTITION BY v.authorisation_id) AS first,
                 a.grant_date,
                 (SELECT p.updated_at FROM reg.proposal p WHERE p.id = v.proposal_id) AS published_at
          FROM reg.spc_version v JOIN reg.authorisation a ON a.id = v.authorisation_id
        )
        UPDATE reg.spc_version v
        SET valid_from = CASE WHEN d.first THEN d.grant_date ELSE coalesce(d.published_at::date, d.grant_date) END,
            recorded_at = CASE WHEN d.first OR d.published_at IS NULL
                               THEN d.grant_date::timestamp AT TIME ZONE 'UTC' ELSE d.published_at END
        FROM dated d WHERE v.id = d.id
        """
    )
    op.alter_column("spc_version", "valid_from", nullable=False, schema="reg")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("spc_version", "recorded_at", schema="reg")
    op.drop_column("spc_version", "valid_from", schema="reg")
