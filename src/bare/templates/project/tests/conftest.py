"""Shared test setup: APP_ENV=test, the <project>_test database (created and
migrated once per run) and one rolled-back transaction per test."""

import base64
import json
import os
from pathlib import Path

os.environ["APP_ENV"] = "test"

from app import config  # noqa: E402

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or config.default_database_url("test")

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from itsdangerous import TimestampSigner  # noqa: E402
from psycopg import sql  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app import database, mail  # noqa: E402
from app.main import app  # noqa: E402

ROOT = Path(__file__).parents[1]


def alembic_config(database_url: str) -> Config:
    alembic = Config(str(ROOT / "alembic.ini"))
    alembic.attributes["database_url"] = database_url
    return alembic


def create_database(database_url: str) -> None:
    """Connects to the `postgres` maintenance database on the same server and
    creates the target database unless it already exists."""
    url = make_url(database_url)
    maintenance = url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(maintenance, autocommit=True) as connection:
        if not connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", [url.database]).fetchone():
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))


@pytest.fixture(scope="session", autouse=True)
def test_database() -> None:
    database_url = config.get_settings().database_url
    create_database(database_url)
    command.upgrade(alembic_config(database_url), "head")


@pytest.fixture(autouse=True)
async def connection(test_database):
    """Every test runs in a transaction that is rolled back afterwards; every
    database.Session() (in the app and in the test) joins it through a savepoint."""
    async with database.engine.connect() as connection:
        transaction = await connection.begin()
        database.Session.configure(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield connection
        finally:
            database.Session.configure(bind=database.engine, join_transaction_mode="conservative_savepoint")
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
    """log_in(account_id) gives `client` a session cookie as the Host's session reads it."""

    def log_in(account_id: int) -> None:
        # The cookie format of Starlette's SessionMiddleware.
        data = base64.b64encode(json.dumps({"account_id": account_id}).encode())
        signer = TimestampSigner(config.get_settings().session_secret)
        client.cookies.set("session", signer.sign(data).decode())

    return log_in
