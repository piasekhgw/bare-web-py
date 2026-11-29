"""Create account, authentication, rate window and post tables."""

import sqlalchemy as sa
from alembic import op

revision = "4122244283e9"
down_revision = "20200101000000"

# UTF-8 hex pairs keep the whitespace checks portable to databases such as LATIN1.
_WHITESPACE = "^(09|0a|0b|0c|0d|1c|1d|1e|1f|20|c285|c2a0|e19a80|e2808[0-9a]|e280a[89f]|e2819f|e38080)*$"


def _create_credentials(table: str) -> None:
    op.create_table(
        table,
        sa.Column("token_digest", sa.Text(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("""token_digest COLLATE "C" ~ '^[0-9a-f]{64}$'""", name=f"ck_{table}_token_digest"),
    )
    op.create_index(f"ix_{table}_account_id", table, ["account_id"])
    op.create_index(f"ix_{table}_expires_at", table, ["expires_at"])


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.CheckConstraint(
            """char_length(email) BETWEEN 1 AND 254
            AND encode(convert_to(email, 'UTF8'), 'hex') ~ '^([0-7][0-9a-f])+$'
            AND email COLLATE "C" = lower(email COLLATE "C")
            AND email COLLATE "C" !~ '^[[:space:]]|[[:space:]]$'""",
            name="ck_accounts_email",
        ),
        sa.CheckConstraint("char_length(password_hash) > 0", name="ck_accounts_password_hash"),
    )
    _create_credentials("auth_sessions")
    _create_credentials("password_reset_grants")
    op.create_table(
        "auth_rate_windows",
        sa.Column("key_digest", sa.Text(), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("""key_digest COLLATE "C" ~ '^[0-9a-f]{64}$'""", name="ck_auth_rate_windows_key_digest"),
        sa.CheckConstraint("expires_at > window_start", name="ck_auth_rate_windows_expires_at"),
        sa.CheckConstraint("count > 0", name="ck_auth_rate_windows_count"),
    )
    op.create_index("ix_auth_rate_windows_expires_at", "auth_rate_windows", ["expires_at"])
    op.create_table(
        "posts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
        ),
        sa.CheckConstraint(
            f"char_length(title) BETWEEN 1 AND 200 AND encode(convert_to(title, 'UTF8'), 'hex') !~ '{_WHITESPACE}'",
            name="ck_posts_title",
        ),
        sa.CheckConstraint(
            f"char_length(body) BETWEEN 1 AND 10000 AND encode(convert_to(body, 'UTF8'), 'hex') !~ '{_WHITESPACE}'",
            name="ck_posts_body",
        ),
    )
    op.create_index(
        "ix_posts_author_created_id", "posts", ["author_id", sa.text("created_at DESC"), sa.text("id DESC")]
    )
    op.execute(
        """
        CREATE FUNCTION preserve_post_created_at() RETURNS trigger AS $$
        BEGIN
          NEW.created_at = OLD.created_at;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER preserve_post_created_at BEFORE UPDATE ON posts "
        "FOR EACH ROW EXECUTE FUNCTION preserve_post_created_at()"
    )
    op.execute("CREATE TRIGGER set_updated_at BEFORE UPDATE ON posts FOR EACH ROW EXECUTE FUNCTION set_updated_at()")


def downgrade() -> None:
    op.drop_table("posts")
    op.execute("DROP FUNCTION preserve_post_created_at()")
    op.drop_table("auth_rate_windows")
    op.drop_table("password_reset_grants")
    op.drop_table("auth_sessions")
    op.drop_table("accounts")
