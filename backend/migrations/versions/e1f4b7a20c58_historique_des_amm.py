"""Historique bitemporel des attributs des AMM (EXF-REF-07, CT-REF-07), en ajout seul.

Revision ID: e1f4b7a20c58
Revises: d9b3a6c41e27
Create Date: 2026-12-02 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e1f4b7a20c58"
down_revision: str | Sequence[str] | None = "d9b3a6c41e27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "authorisation_version",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("authorisation_id", sa.Text(), sa.ForeignKey("reg.authorisation.id"), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False),
        sa.Column("proposal_id", sa.Integer(), sa.ForeignKey("reg.proposal.id"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema="reg",
    )
    op.create_index(
        "authorisation_version_authorisation_id", "authorisation_version", ["authorisation_id"], schema="reg"
    )
    op.execute(
        "CREATE TRIGGER authorisation_version_append_only BEFORE UPDATE OR DELETE ON reg.authorisation_version "
        "FOR EACH ROW EXECUTE FUNCTION integration.reject_mutation()"
    )
    # État actuel de chaque AMM, valable depuis l'octroi. Faute d'historique de saisie, il est réputé connu depuis
    # l'octroi, comme les événements du jeu A10.
    op.execute(
        """
        INSERT INTO reg.authorisation_version (authorisation_id, valid_from, recorded_at, "values")
        SELECT id, grant_date, grant_date::timestamp AT TIME ZONE 'UTC',
               jsonb_build_object(
                 'ma_number', ma_number, 'procedure', procedure, 'holder', holder,
                 'manufacturer', manufacturer, 'dispensing_condition', dispensing_condition,
                 'grant_date', to_char(grant_date, 'YYYY-MM-DD'),
                 'expiry_date', to_char(expiry_date, 'YYYY-MM-DD'),
                 'expiry_is_computed', expiry_is_computed, 'renewal_pending', renewal_pending)
        FROM reg.authorisation
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("authorisation_version", schema="reg")
