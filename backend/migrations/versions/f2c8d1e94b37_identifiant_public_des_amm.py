"""Identifiant public lisible et stable des AMM (EXD-02, CT-REF-04).

Revision ID: f2c8d1e94b37
Revises: e1f4b7a20c58
Create Date: 2026-12-02 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2c8d1e94b37"
down_revision: str | Sequence[str] | None = "e1f4b7a20c58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Un numéro tiré d'une séquence n'est jamais réutilisé, même après un retour arrière ; il est préfixé de la
    # juridiction d'octroi, comme RP-CM-000123 dans le D5.
    op.execute("CREATE SEQUENCE reg.authorisation_public_number")
    op.add_column("authorisation", sa.Column("public_id", sa.Text(), nullable=True), schema="reg")
    op.execute(
        """
        CREATE FUNCTION reg.assign_public_id() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          NEW.public_id := 'RP-' || NEW.jurisdiction_code || '-'
                           || lpad(nextval('reg.authorisation_public_number')::text, 6, '0');
          RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION reg.keep_public_id() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.public_id IS DISTINCT FROM OLD.public_id THEN
            RAISE EXCEPTION 'identifiant public % non modifiable (EXD-02)', OLD.public_id
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;
          RETURN NEW;
        END $$
        """
    )
    # AMM existantes : numérotées dans l'ordre d'octroi.
    op.execute(
        """
        WITH ordered AS (
          SELECT id, jurisdiction_code, row_number() OVER (ORDER BY grant_date, id) AS n FROM reg.authorisation
        )
        UPDATE reg.authorisation a
        SET public_id = 'RP-' || o.jurisdiction_code || '-' || lpad(o.n::text, 6, '0')
        FROM ordered o WHERE a.id = o.id
        """
    )
    op.execute("SELECT setval('reg.authorisation_public_number', (SELECT count(*) FROM reg.authorisation) + 1, false)")
    op.alter_column("authorisation", "public_id", nullable=False, schema="reg")
    op.create_unique_constraint("uq_authorisation_public_id", "authorisation", ["public_id"], schema="reg")
    op.execute(
        "CREATE TRIGGER authorisation_public_id_assigned BEFORE INSERT ON reg.authorisation "
        "FOR EACH ROW EXECUTE FUNCTION reg.assign_public_id()"
    )
    op.execute(
        "CREATE TRIGGER authorisation_public_id_kept BEFORE UPDATE ON reg.authorisation "
        "FOR EACH ROW EXECUTE FUNCTION reg.keep_public_id()"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP TRIGGER authorisation_public_id_kept ON reg.authorisation")
    op.execute("DROP TRIGGER authorisation_public_id_assigned ON reg.authorisation")
    op.drop_column("authorisation", "public_id", schema="reg")
    op.execute("DROP FUNCTION reg.keep_public_id()")
    op.execute("DROP FUNCTION reg.assign_public_id()")
    op.execute("DROP SEQUENCE reg.authorisation_public_number")
