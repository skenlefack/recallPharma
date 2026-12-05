"""Alertes publiées sous double contrôle : proposées par le responsable réglementaire, contrôlées par un second
validateur (EXF-ALR-01, CT-ALR-01).

Revision ID: b5e9c2a7d814
Revises: a3d6f0b81c42
Create Date: 2026-12-05 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5e9c2a7d814"
down_revision: str | Sequence[str] | None = "a3d6f0b81c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Les alertes existantes (jeu A10, cycle de vie) restent publiées.
    op.add_column(
        "safety_notice", sa.Column("state", sa.Text(), server_default="publiée", nullable=False), schema="reg"
    )
    op.add_column(
        "safety_notice",
        sa.Column("proposed_by", sa.Text(), sa.ForeignKey("core.account.id"), nullable=True),
        schema="reg",
    )
    op.add_column(
        "safety_notice",
        sa.Column("checked_by", sa.Text(), sa.ForeignKey("core.account.id"), nullable=True),
        schema="reg",
    )
    op.add_column("safety_notice", sa.Column("check_reason", sa.Text(), nullable=True), schema="reg")
    op.create_check_constraint(
        op.f("ck_safety_notice_state"),
        "safety_notice",
        "state IN ('en attente de contrôle','publiée','rejetée')",
        schema="reg",
    )
    op.create_check_constraint(
        op.f("ck_safety_notice_second_person"),
        "safety_notice",
        "checked_by IS NULL OR checked_by <> proposed_by",
        schema="reg",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_safety_notice_second_person"), "safety_notice", schema="reg")
    op.drop_constraint(op.f("ck_safety_notice_state"), "safety_notice", schema="reg")
    for column in ("check_reason", "checked_by", "proposed_by", "state"):
        op.drop_column("safety_notice", column, schema="reg")
