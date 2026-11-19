"""Trigger function behind every `updated_at` column: modules add

    CREATE TRIGGER set_updated_at BEFORE UPDATE ON <table>
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()

to their own tables. A database trigger (not an ORM hook) also covers plain
UPDATE statements and upserts.

The fixed timestamp sorts before the migrations of every module.
"""

from alembic import op

revision = "20200101000000"
down_revision = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
          NEW.updated_at = CURRENT_TIMESTAMP;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION set_updated_at()")
