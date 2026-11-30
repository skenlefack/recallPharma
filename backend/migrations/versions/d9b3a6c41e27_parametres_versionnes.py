"""Paramètres versionnés sous double contrôle : textes des bandeaux, délai de revérification (EXF-ADM-04).

Revision ID: d9b3a6c41e27
Revises: c5a8f2e19d64
Create Date: 2026-12-01 08:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d9b3a6c41e27"
down_revision: str | Sequence[str] | None = "c5a8f2e19d64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "parameter_change",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("jurisdiction", sa.String(8), sa.ForeignKey("reg.jurisdiction.code"), nullable=True),
        sa.Column("value", postgresql.JSONB(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("proposed_by", sa.Text(), sa.ForeignKey("core.account.id"), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decided_by", sa.Text(), sa.ForeignKey("core.account.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("state IN ('en attente d''approbation', 'approuvé', 'rejeté')", name="state"),
        sa.PrimaryKeyConstraint("id"),
        schema="core",
    )
    op.create_index(
        "parameter_change_applicable", "parameter_change", ["key", "jurisdiction", "effective_from"], schema="core"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("parameter_change_applicable", table_name="parameter_change", schema="core")
    op.drop_table("parameter_change", schema="core")
