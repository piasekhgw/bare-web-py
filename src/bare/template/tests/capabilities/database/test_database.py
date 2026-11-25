import io
import re
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Column, ForeignKey, Integer, String, Table, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import CreateTable

from app.capabilities.database import Base, Session, get_session
from app.capabilities.database.config import NAME, DatabaseSettings

ROOT = Path(__file__).parents[3]
VERSIONS = ROOT / "app" / "capabilities" / "database" / "migrations" / "versions"


def scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))


@pytest.mark.spec("Session access", "A session reaches the database")
async def test_session_reaches_the_database():
    async with Session() as session:
        assert await session.scalar(text("SELECT 1")) == 1


@pytest.mark.spec("Session access", "The dependency yields a session")
async def test_dependency_yields_a_session():
    sessions = [session async for session in get_session()]

    assert len(sessions) == 1
    assert isinstance(sessions[0], AsyncSession)


@pytest.mark.spec("Database URL", "A postgres URL uses psycopg")
@pytest.mark.parametrize("url", ["postgres://user@db.example.com/app", "postgresql://user@db.example.com/app"])
def test_postgres_url_uses_psycopg(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)

    assert DatabaseSettings().database_url == "postgresql+psycopg://user@db.example.com/app"


@pytest.mark.spec("Database URL", "The local default")
def test_local_default_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert DatabaseSettings().database_url == f"postgresql+psycopg://localhost/{NAME}_development"


@pytest.mark.spec("Declarative base", "Constraint names follow the naming convention")
def test_constraint_names_follow_the_naming_convention():
    parent = Table("bare_parent", Base.metadata, Column("id", Integer, primary_key=True))
    child = Table(
        "bare_child",
        Base.metadata,
        Column("id", Integer, primary_key=True),
        Column("email", String, unique=True),
        Column("parent_id", ForeignKey("bare_parent.id")),
    )
    try:
        ddl = str(CreateTable(child).compile(dialect=postgresql.dialect()))
    finally:
        Base.metadata.remove(child)
        Base.metadata.remove(parent)

    assert "CONSTRAINT pk_bare_child PRIMARY KEY" in ddl
    assert "CONSTRAINT uq_bare_child_email UNIQUE" in ddl
    assert "CONSTRAINT fk_bare_child_parent_id_bare_parent FOREIGN KEY" in ddl


@pytest.mark.spec("Migrations", "One head")
def test_migrations_form_one_chain():
    assert len(scripts().get_heads()) == 1, "several heads: run uv run alembic merge heads -m merge_heads"


@pytest.mark.spec("Migrations", "Timestamped file names")
def test_migration_filenames_start_with_utc_timestamps():
    paths = list(VERSIONS.glob("*.py"))

    assert paths
    for path in paths:
        assert re.fullmatch(r"\d{14}_[a-z0-9_]+\.py", path.name), (
            f"{path.name}: migrations must be named <YYYYMMDDHHMMSS>_<snake_case>.py "
            "(use uv run alembic revision -m snake_case_name)"
        )


@pytest.mark.spec("Migrations", "Upgrade and downgrade an empty database")
def test_upgrade_and_downgrade_an_empty_database(empty_database):
    command.upgrade(empty_database, "head")
    command.downgrade(empty_database, "base")
    command.upgrade(empty_database, "head")

    url = make_url(empty_database.attributes["database_url"]).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as connection:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert row is not None
    assert row[0] == scripts().get_current_head()


@pytest.mark.spec("Migrations", "Offline SQL")
def test_migrations_render_offline_sql(empty_database):
    empty_database.output_buffer = io.StringIO()

    command.upgrade(empty_database, "head", sql=True)

    assert "CREATE OR REPLACE FUNCTION set_updated_at()" in empty_database.output_buffer.getvalue()


@pytest.mark.spec("updated_at trigger function", "An update sets updated_at")
async def test_update_sets_updated_at(connection):
    await connection.execute(text("CREATE TEMPORARY TABLE stamped (id int PRIMARY KEY, updated_at timestamptz)"))
    await connection.execute(
        text("CREATE TRIGGER set_updated_at BEFORE UPDATE ON stamped FOR EACH ROW EXECUTE FUNCTION set_updated_at()")
    )
    await connection.execute(text("INSERT INTO stamped VALUES (1, '2000-01-01')"))

    await connection.execute(text("UPDATE stamped SET id = 1"))

    assert await connection.scalar(text("SELECT updated_at = CURRENT_TIMESTAMP FROM stamped")) is True
