"""Rubriques de RCP extraites d'un document déposé : lien vers le document source.

Revision ID: b8d2e6f41c03
Revises: a3f9c1d27e45
Create Date: 2026-11-28 08:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d2e6f41c03"
down_revision: str | Sequence[str] | None = "a3f9c1d27e45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("spc_section", sa.Column("source_document_id", sa.Integer(), nullable=True), schema="reg")
    op.create_foreign_key(
        "spc_section_source_document_id_fkey",
        "spc_section",
        "source_document",
        ["source_document_id"],
        ["id"],
        source_schema="reg",
        referent_schema="reg",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("spc_section_source_document_id_fkey", "spc_section", schema="reg", type_="foreignkey")
    op.drop_column("spc_section", "source_document_id", schema="reg")
