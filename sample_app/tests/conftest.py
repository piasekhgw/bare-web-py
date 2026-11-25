"""Shared test setup: APP_ENV=test, the test database (created and migrated once
per run) and one rolled-back transaction per test.

TEST_DATABASE_URL selects the test database (`bare implement` gives every
concurrent task its own); it defaults to the local <project>_test database.
"""

import base64
import json
import os
from pathlib import Path

os.environ["APP_ENV"] = "test"

from app.capabilities.database.config import default_database_url  # noqa: E402

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or default_database_url("test")

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from itsdangerous import TimestampSigner  # noqa: E402
from psycopg import sql  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.capabilities import mail  # noqa: E402
from app.capabilities.database import config as database_config  # noqa: E402
from app.capabilities.database import session as database_session  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402

ROOT = Path(__file__).parents[1]


def alembic_config(database_url: str) -> Config:
    alembic = Config(str(ROOT / "alembic.ini"))
    alembic.attributes["database_url"] = database_url
    return alembic


def _maintenance_url(database_url: str) -> tuple[str, str]:
    url = make_url(database_url)
    assert url.database, f"DATABASE_URL names no database: {database_url}"
    return url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False), url.database


def create_database(database_url: str) -> None:
    """Connects to the `postgres` maintenance database on the same server and
    creates the target database unless it already exists."""
    maintenance, name = _maintenance_url(database_url)
    with psycopg.connect(maintenance, autocommit=True) as connection:
        if not connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def drop_database(database_url: str) -> None:
    maintenance, name = _maintenance_url(database_url)
    with psycopg.connect(maintenance, autocommit=True) as connection:
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session", autouse=True)
def test_database() -> None:
    database_url = database_config.get_settings().database_url
    create_database(database_url)
    command.upgrade(alembic_config(database_url), "head")


@pytest.fixture
def empty_database():
    """An Alembic Config bound to a new empty database, dropped afterwards (migration tests)."""
    url = make_url(database_config.get_settings().database_url)
    database_url = url.set(database=f"{url.database}_empty").render_as_string(hide_password=False)
    drop_database(database_url)
    create_database(database_url)
    try:
        yield alembic_config(database_url)
    finally:
        drop_database(database_url)


@pytest.fixture(autouse=True)
async def connection(test_database):
    """Every test runs in a transaction that is rolled back afterwards; every
    Session() (in the app and in the test) joins it through a savepoint."""
    async with database_session.engine.connect() as connection:
        transaction = await connection.begin()
        database_session.Session.configure(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield connection
        finally:
            database_session.Session.configure(
                bind=database_session.engine, join_transaction_mode="conservative_savepoint"
            )
            await transaction.rollback()


@pytest.fixture(autouse=True)
def outbox() -> list:
    mail.outbox.clear()
    return mail.outbox


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client


@pytest.fixture
def log_in(client):
    """log_in(account_id) gives `client` a session cookie as the security capability reads it."""

    def log_in(account_id: int) -> None:
        # The cookie format of Starlette's SessionMiddleware.
        data = base64.b64encode(json.dumps({"account_id": account_id}).encode())
        signer = TimestampSigner(get_settings().session_secret)
        client.cookies.set("session", signer.sign(data).decode())

    return log_in
