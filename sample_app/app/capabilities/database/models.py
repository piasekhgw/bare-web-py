"""Every SQLAlchemy model of the application: the `database` capability owns the
whole schema. Declare models on `Base` and re-export them from __init__.py;
write their tables in a migration (migrations/versions/, by hand).

An `updated_at` column is maintained by the set_updated_at() trigger function:

    CREATE TRIGGER set_updated_at BEFORE UPDATE ON <table>
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()
"""

from datetime import datetime
from hashlib import sha256
from typing import cast
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Connection,
    Constraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Index,
    MetaData,
    Table,
    Text,
    event,
    inspect,
    text,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, Mapper, attributes, mapped_column


def _check_expression_id(constraint: Constraint, _table: Table) -> str:
    # Textual checks and several checks on one column need distinct names.
    check = cast(CheckConstraint, constraint)
    expression = check.sqltext.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    return sha256(str(expression).encode()).hexdigest()[:16]


# Unnamed constraints get stable names so migrations can refer to them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(check_expression_id)s",
    "check_expression_id": _check_expression_id,
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            """char_length(email) BETWEEN 1 AND 254
            AND encode(convert_to(email, 'UTF8'), 'hex') ~ '^([0-7][0-9a-f])+$'
            AND email COLLATE "C" = lower(email COLLATE "C")
            AND email COLLATE "C" !~ '^[[:space:]]|[[:space:]]$'""",
            name="ck_accounts_email",
        ),
        CheckConstraint("char_length(password_hash) > 0", name="ck_accounts_password_hash"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint("""token_digest COLLATE "C" ~ '^[0-9a-f]{64}$'""", name="ck_auth_sessions_token_digest"),
    )

    token_digest: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class PasswordResetGrant(Base):
    __tablename__ = "password_reset_grants"
    __table_args__ = (
        CheckConstraint(
            """token_digest COLLATE "C" ~ '^[0-9a-f]{64}$'""", name="ck_password_reset_grants_token_digest"
        ),
    )

    token_digest: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuthRateWindow(Base):
    __tablename__ = "auth_rate_windows"
    __table_args__ = (
        CheckConstraint("""key_digest COLLATE "C" ~ '^[0-9a-f]{64}$'""", name="ck_auth_rate_windows_key_digest"),
        CheckConstraint("expires_at > window_start", name="ck_auth_rate_windows_expires_at"),
        CheckConstraint("count > 0", name="ck_auth_rate_windows_count"),
    )

    key_digest: Mapped[str] = mapped_column(Text, primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    count: Mapped[int]


# UTF-8 bytes for Unicode whitespace, including the ASCII whitespace controls.
# Matching hex keeps the DDL representable even in non-Unicode database encodings.
_WHITESPACE = "^(09|0a|0b|0c|0d|1c|1d|1e|1f|20|c285|c2a0|e19a80|e2808[0-9a]|e280a[89f]|e2819f|e38080)*$"


class Post(Base):
    __tablename__ = "posts"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(
            f"char_length(title) BETWEEN 1 AND 200 AND encode(convert_to(title, 'UTF8'), 'hex') !~ '{_WHITESPACE}'",
            name="ck_posts_title",
        ),
        CheckConstraint(
            f"char_length(body) BETWEEN 1 AND 10000 AND encode(convert_to(body, 'UTF8'), 'hex') !~ '{_WHITESPACE}'",
            name="ck_posts_body",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    author_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), server_onupdate=FetchedValue()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), server_onupdate=FetchedValue()
    )

    Index("ix_posts_author_created_id", author_id, created_at.desc(), id.desc())


@event.listens_for(Post, "before_update")
def _fetch_post_timestamps(_mapper: Mapper[Post], _connection: Connection, post: Post) -> None:
    # SQLAlchemy omits explicitly bound values from eager UPDATE defaults.
    # Use column expressions so RETURNING loads the values set by PostgreSQL.
    state = inspect(post)
    for column in (Post.created_at, Post.updated_at):
        if state.attrs[column.key].history.has_changes():
            attributes.set_attribute(post, column.key, column)
