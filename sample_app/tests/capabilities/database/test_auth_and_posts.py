import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from psycopg import sql
from sqlalchemy import func, insert, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from app.capabilities.database import Account, AuthRateWindow, AuthSession, PasswordResetGrant, Post, Session

PREVIOUS = "20200101000000"
NEW_TABLES = ("accounts", "auth_sessions", "password_reset_grants", "auth_rate_windows", "posts")


@pytest.fixture(params=["UTF8", "LATIN1"])
def migration_database(empty_database, request):
    url = make_url(empty_database.attributes["database_url"])
    if request.param == "UTF8":
        yield empty_database
        return

    name = f"bare_latin1_{uuid4().hex}"
    maintenance = url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(maintenance, autocommit=True) as connection:
        connection.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'LATIN1' LOCALE 'C'").format(sql.Identifier(name))
        )
    empty_database.attributes["database_url"] = url.set(database=name).render_as_string(hide_password=False)
    try:
        yield empty_database
    finally:
        with psycopg.connect(maintenance, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def connect(config):
    url = make_url(config.attributes["database_url"]).set(drivername="postgresql")
    return psycopg.connect(url.render_as_string(hide_password=False), autocommit=True)


@pytest.mark.spec("Account and post migration", "Upgrade from the previous head")
@pytest.mark.spec("Account and post migration", "Downgrade removes the new schema")
def test_migration_preserves_preceding_schema(migration_database):
    command.upgrade(migration_database, PREVIOUS)
    with connect(migration_database) as connection:
        connection.execute("CREATE TABLE existing_records (id int PRIMARY KEY, updated_at timestamptz)")
        connection.execute(
            "CREATE TRIGGER set_updated_at BEFORE UPDATE ON existing_records "
            "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
        )
        connection.execute("INSERT INTO existing_records VALUES (42, '2000-01-01')")
        command.upgrade(migration_database, "head")
        assert connection.execute(
            "UPDATE existing_records SET id = 42 RETURNING updated_at = CURRENT_TIMESTAMP"
        ).fetchone() == (True,)
        account = connection.execute(
            "INSERT INTO accounts (email, password_hash) VALUES ('a@example.com', 'encoded') RETURNING id"
        ).fetchone()
        assert account is not None
        (account_id,) = account
        connection.execute("INSERT INTO auth_sessions VALUES (%s, %s, CURRENT_TIMESTAMP)", ("a" * 64, account_id))
        connection.execute(
            "INSERT INTO password_reset_grants VALUES (%s, %s, CURRENT_TIMESTAMP)", ("b" * 64, account_id)
        )
        connection.execute(
            "INSERT INTO auth_rate_windows VALUES (%s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP + interval '1 hour', 1)",
            ("c" * 64,),
        )
        connection.execute("INSERT INTO posts (author_id, title, body) VALUES (%s, 'Café', 'body')", (account_id,))
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "INSERT INTO posts (author_id, title, body) VALUES (%s, %s, 'body')", (account_id, "\xa0")
            )

        expected_indexes = {
            "ix_auth_sessions_account_id",
            "ix_auth_sessions_expires_at",
            "ix_password_reset_grants_account_id",
            "ix_password_reset_grants_expires_at",
            "ix_auth_rate_windows_expires_at",
        }
        indexes = connection.execute("SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()")
        assert expected_indexes <= {name for (name,) in indexes}

        command.downgrade(migration_database, PREVIOUS)
        for table in NEW_TABLES:
            assert connection.execute("SELECT to_regclass(%s)", (table,)).fetchone() == (None,)
        assert connection.execute("SELECT id FROM existing_records").fetchone() == (42,)
        assert connection.execute(
            "UPDATE existing_records SET id = 43 RETURNING updated_at = CURRENT_TIMESTAMP"
        ).fetchone() == (True,)


@pytest.mark.spec("Account and post migration", "Upgrade from the previous head")
def test_revision_renders_offline(empty_database):
    output = io.StringIO()
    empty_database.output_buffer = output
    command.upgrade(empty_database, f"{PREVIOUS}:head", sql=True)
    ddl = output.getvalue()
    for table in NEW_TABLES:
        assert f"CREATE TABLE {table} (" in ddl
    assert "EXECUTE FUNCTION set_updated_at()" in ddl
    ddl.encode("ascii")

    output.seek(0)
    output.truncate()
    command.downgrade(empty_database, f"head:{PREVIOUS}", sql=True)
    for table in NEW_TABLES:
        assert f"DROP TABLE {table};" in output.getvalue()


@pytest.mark.spec("Account records", "Accounts have unique normalized addresses")
async def test_account_constraints():
    async with Session() as session:
        account = Account(email="a" * 242 + "@example.com", password_hash="encoded")
        session.add(account)
        await session.flush()
        assert isinstance(account.id, UUID)
        for email, password_hash in [
            (account.email, "other"),
            ("A@example.com", "encoded"),
            ("é@example.com", "encoded"),
            (" a@example.com", "encoded"),
            ("a@example.com\t", "encoded"),
            (account.email + " ", "encoded"),
            ("a" + account.email, "encoded"),
            (None, "encoded"),
            ("", "encoded"),
            ("b@example.com", None),
            ("b@example.com", ""),
        ]:
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(Account(email=email, password_hash=password_hash))
                    await session.flush()
        assert (await session.scalars(select(Account))).all() == [account]
        assert account.password_hash == "encoded"


@pytest.mark.spec("Session and recovery records", "Credentials reference their owner")
@pytest.mark.parametrize("model", [AuthSession, PasswordResetGrant])
async def test_credentials_constraints_and_cascade(model):
    now = datetime.now(UTC)
    async with Session() as session:
        owner = Account(email="owner@example.com", password_hash="encoded")
        session.add(owner)
        await session.flush()
        for digest, account_id, expiry in [
            ("a" * 64, uuid4(), now),
            ("a" * 63, owner.id, now),
            ("a" * 64 + " ", owner.id, now),
            ("A" * 64, owner.id, now),
            ("g" * 64, owner.id, now),
            (None, owner.id, now),
            ("a" * 64, None, now),
            ("a" * 64, owner.id, None),
        ]:
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    await session.execute(
                        insert(model).values(token_digest=digest, account_id=account_id, expires_at=expiry)
                    )
        for digest in ("a" * 64, "b" * 64):
            session.add(model(token_digest=digest, account_id=owner.id, expires_at=now))
        await session.flush()
        assert await session.scalar(select(func.count()).select_from(model)) == 2
        await session.delete(owner)
        await session.flush()
        assert await session.scalar(select(func.count()).select_from(model)) == 0


@pytest.mark.spec("Rate limit records", "Rate windows can be updated atomically")
def test_concurrent_upserts_and_rate_constraints(empty_database):
    command.upgrade(empty_database, "head")
    start = datetime.now(UTC)
    expiry = start + timedelta(minutes=1)
    key = "a" * 64
    ready = Barrier(2)
    statement = """
        INSERT INTO auth_rate_windows (key_digest, window_start, expires_at, count) VALUES (%s, %s, %s, 1)
        ON CONFLICT (key_digest, window_start) DO UPDATE SET count = auth_rate_windows.count + 1
    """

    def increment():
        with connect(empty_database) as connection, connection.transaction():
            ready.wait(timeout=10)
            connection.execute(statement, (key, start, expiry))

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(increment) for _ in range(2)]
        for future in futures:
            future.result()

    with connect(empty_database) as connection:
        assert connection.execute("SELECT * FROM auth_rate_windows").fetchall() == [(key, start, expiry, 2)]
        insert = "INSERT INTO auth_rate_windows (key_digest, window_start, expires_at, count) VALUES (%s, %s, %s, %s)"
        for digest, end, count in [
            ("b" * 64, expiry, 0),
            ("b" * 64, expiry, -1),
            ("b" * 64, start, 1),
            ("b" * 64, start - timedelta(seconds=1), 1),
            ("B" * 64, expiry, 1),
        ]:
            with pytest.raises(psycopg.errors.CheckViolation):
                connection.execute(insert, (digest, start, end, count))


@pytest.mark.spec("Rate limit records", "Rate windows can be updated atomically")
async def test_rate_window_model_round_trip():
    start = datetime.now(UTC)
    end = start + timedelta(minutes=1)
    async with Session() as session:
        for window_start in (start, end):
            session.add(
                AuthRateWindow(
                    key_digest="a" * 64,
                    window_start=window_start,
                    expires_at=window_start + timedelta(minutes=1),
                    count=1,
                )
            )
        await session.flush()
        session.expunge_all()
        window = await session.get(AuthRateWindow, ("a" * 64, start))
        assert window is not None
        assert (window.expires_at, window.count) == (end, 1)
        assert await session.scalar(select(func.count()).select_from(AuthRateWindow)) == 2


@pytest.mark.spec("Owned post records", "Posts require an owner and content")
async def test_post_constraints_and_cascade():
    async with Session() as session:
        owner = Account(email="author@example.com", password_hash="encoded")
        session.add(owner)
        await session.flush()
        for author_id, title, body in [
            (uuid4(), "title", "body"),
            (None, "title", "body"),
            (owner.id, None, "body"),
            (owner.id, "title", None),
            (owner.id, "", "body"),
            (owner.id, "title", ""),
            (owner.id, " \t\u1680", "body"),
            (owner.id, "title", "\u2003\u3000\n"),
            (owner.id, "x" * 201, "body"),
            (owner.id, "x" * 200 + " ", "body"),
            (owner.id, "title", "x" * 10001),
            (owner.id, "title", "x" * 10000 + " "),
        ]:
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(Post(author_id=author_id, title=title, body=body))
                    await session.flush()
        post = Post(author_id=owner.id, title="é" * 200, body="x" * 10000)
        session.add(post)
        await session.flush()
        assert isinstance(post.id, UUID)
        assert post.created_at.tzinfo is not None
        assert post.created_at == post.updated_at
        post_id = post.id
        session.expunge(post)
        await session.delete(owner)
        await session.flush()
        assert await session.get(Post, post_id) is None


@pytest.mark.spec("Post query index and timestamps", "Editing preserves creation time")
def test_editing_preserves_creation_time(empty_database):
    command.upgrade(empty_database, "head")
    with connect(empty_database) as connection:
        with connection.transaction():
            account = connection.execute(
                "INSERT INTO accounts (email, password_hash) VALUES ('author@example.com', 'encoded') RETURNING id"
            ).fetchone()
            assert account is not None
            (account_id,) = account
            post = connection.execute(
                "INSERT INTO posts (author_id, title, body) VALUES (%s, 'title', 'body') "
                "RETURNING id, created_at, updated_at",
                (account_id,),
            ).fetchone()
            assert post is not None
            post_id, created, updated = post
            assert created == updated

        edited = connection.execute(
            "UPDATE posts SET title = 'edited', created_at = '2000-01-01', updated_at = '2000-01-01' "
            "WHERE id = %s RETURNING created_at, updated_at, CURRENT_TIMESTAMP",
            (post_id,),
        ).fetchone()
        assert edited is not None
        created_after, updated_after, transaction_time = edited
        assert created_after == created
        assert updated_after == transaction_time
        assert updated_after > updated

        index = connection.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() AND tablename = 'posts' "
            "AND indexname = 'ix_posts_author_created_id'"
        ).fetchone()
        assert index is not None
        assert index[0].endswith("USING btree (author_id, created_at DESC, id DESC)")


@pytest.mark.spec("Post query index and timestamps", "Editing preserves creation time")
async def test_orm_edit_preserves_creation_time(empty_database):
    command.upgrade(empty_database, "head")
    engine = create_async_engine(empty_database.attributes["database_url"])
    try:
        async with Session(bind=engine) as session:
            owner = Account(email="author@example.com", password_hash="encoded")
            session.add(owner)
            await session.flush()
            post = Post(author_id=owner.id, title="title", body="body")
            session.add(post)
            await session.commit()
            created = post.created_at

            transaction_time = await session.scalar(select(func.now()))
            post.created_at = datetime(2000, 1, 1, tzinfo=UTC)
            post.title = "edited"
            await session.commit()

            stored_creation = await session.scalar(select(Post.created_at).where(Post.id == post.id))
            assert post.created_at == stored_creation == created
            assert post.updated_at == transaction_time

            transaction_time = await session.scalar(select(func.now()))
            post.updated_at = datetime(2000, 1, 1, tzinfo=UTC)
            await session.commit()
            assert post.created_at == created
            assert post.updated_at == transaction_time
    finally:
        await engine.dispose()
