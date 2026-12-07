"""Substances (synonymes, CAS, classement antimicrobien versionné), index ATCvet et présentations (EXF-REF-01,
EXF-REF-03, EXF-AMR-01).

Revision ID: a7c3e5f80b12
Revises: b5e9c2a7d814
Create Date: 2026-12-07 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7c3e5f80b12"
down_revision: str | Sequence[str] | None = "b5e9c2a7d814"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "atcvet_term",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("edition", sa.Text(), nullable=False),
        sa.Column("obsolete", sa.Boolean(), server_default="false", nullable=False),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_atcvet_term")),
        schema="reg",
    )
    # Les codes déjà portés par une substance entrent dans l'index ; le chargement du référentiel les complète.
    op.execute(
        "INSERT INTO reg.atcvet_term (code, label, edition) "
        "SELECT DISTINCT ON (atcvet_code) atcvet_code, inn_name, 'non précisée' FROM reg.substance "
        "WHERE atcvet_code IS NOT NULL ORDER BY atcvet_code, inn_name"
    )
    op.add_column(
        "substance",
        sa.Column("synonyms", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        schema="reg",
    )
    op.add_column("substance", sa.Column("cas_number", sa.Text(), nullable=True), schema="reg")
    op.add_column("substance", sa.Column("antimicrobial_class", sa.Text(), nullable=True), schema="reg")
    op.add_column("substance", sa.Column("who_list_version", sa.Text(), nullable=True), schema="reg")
    op.add_column("substance", sa.Column("woah_list_version", sa.Text(), nullable=True), schema="reg")
    op.create_unique_constraint(op.f("uq_substance_cas_number"), "substance", ["cas_number"], schema="reg")
    op.create_foreign_key(
        op.f("fk_substance_atcvet_code_atcvet_term"),
        "substance",
        "atcvet_term",
        ["atcvet_code"],
        ["code"],
        source_schema="reg",
        referent_schema="reg",
    )

    op.create_table(
        "presentation",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("product_id", sa.Text(), sa.ForeignKey("reg.product.id"), nullable=False),
        sa.Column("container", sa.Text(), nullable=False),
        sa.Column("pack_size_value", sa.Numeric(20, 8), nullable=False),
        sa.Column("pack_size_unit", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("recorded_by", sa.Text(), nullable=True),
        sa.CheckConstraint("pack_size_value > 0", name=op.f("ck_presentation_positive")),
        sa.UniqueConstraint(
            "product_id", "container", "pack_size_value", "pack_size_unit", name=op.f("uq_presentation")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_presentation")),
        schema="reg",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("presentation", schema="reg")
    op.drop_constraint(op.f("fk_substance_atcvet_code_atcvet_term"), "substance", schema="reg", type_="foreignkey")
    op.drop_constraint(op.f("uq_substance_cas_number"), "substance", schema="reg", type_="unique")
    for column in ("woah_list_version", "who_list_version", "antimicrobial_class", "cas_number", "synonyms"):
        op.drop_column("substance", column, schema="reg")
    op.drop_table("atcvet_term", schema="reg")
