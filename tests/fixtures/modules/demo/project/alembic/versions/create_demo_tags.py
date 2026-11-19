import sqlalchemy as sa
from alembic import op

revision = "revision_placeholder"
down_revision = "down_revision_placeholder"


def upgrade() -> None:
    op.create_table("demo_tags", sa.Column("id", sa.BigInteger, primary_key=True))


def downgrade() -> None:
    op.drop_table("demo_tags")
