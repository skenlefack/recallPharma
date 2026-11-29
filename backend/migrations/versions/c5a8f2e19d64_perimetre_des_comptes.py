"""Périmètre d'écriture des comptes : juridictions où le compte prépare et valide (CT-ADM-01).

Revision ID: c5a8f2e19d64
Revises: b8d2e6f41c03
Create Date: 2026-11-30 08:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c5a8f2e19d64"
down_revision: str | Sequence[str] | None = "b8d2e6f41c03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "account",
        sa.Column("jurisdictions", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        schema="core",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("account", "jurisdictions", schema="core")
