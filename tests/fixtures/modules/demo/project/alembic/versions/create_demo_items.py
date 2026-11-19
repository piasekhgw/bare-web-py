import sqlalchemy as sa
from alembic import op

revision = "revision_placeholder"
down_revision = "down_revision_placeholder"


def upgrade() -> None:
    op.create_table(
        "demo_items",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("owner_id", sa.BigInteger, sa.ForeignKey("owner_table_placeholder.id"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("demo_items")
