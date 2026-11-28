import io
import re
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, Column, ForeignKey, Integer, MetaData, String, Table, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.database import Base, Session, get_session
from app.capabilities.database.config import DatabaseSettings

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


@pytest.mark.spec("Confidential database errors", "Statement errors omit bound parameter values")
async def test_statement_error_hides_parameter_values():
    marker = "private-bound-value"
    async with Session() as session:
        with pytest.raises(DBAPIError) as caught:
            await session.execute(text("SELECT 1 / 0, CAST(:value AS text)"), {"value": marker})
    assert marker not in str(caught.value)
    assert "division by zero" in str(caught.value)


@pytest.mark.spec("Database URL", "A postgres URL uses psycopg")
@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg", "postgresql+asyncpg"])
def test_postgres_url_uses_psycopg(monkeypatch, scheme):
    components = "user:p%40ss@db.example.com:5544/app?sslmode=require&connect_timeout=5"
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://{components}")

    assert DatabaseSettings().database_url == f"postgresql+psycopg://{components}"


@pytest.mark.spec("Database URL", "An unsupported database URL is rejected")
@pytest.mark.parametrize("url", ["mysql://user:private-value@db/app", "private-value"])
def test_unsupported_database_url_is_rejected_without_showing_value(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)

    with pytest.raises(ValidationError, match="DATABASE_URL must be a PostgreSQL URL") as caught:
        DatabaseSettings()

    assert "private-value" not in str(caught.value)


@pytest.mark.spec("Database URL", "The local default")
@pytest.mark.parametrize("project_name", ["example_app", "example-app"])
def test_local_default_url(monkeypatch, project_name):
    monkeypatch.setattr("app.capabilities.database.config.NAME", project_name)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert DatabaseSettings().database_url == "postgresql+psycopg://localhost/example_app_development"


@pytest.mark.spec("Declarative base", "An unnamed check can be created and removed")
async def test_unnamed_checks_can_be_created_and_removed(connection):
    parent = Table("bare_parent", Base.metadata, Column("id", Integer, primary_key=True))
    positive = CheckConstraint("id > 0")
    below_ten = CheckConstraint("id < 10")
    child = Table(
        "bare_child",
        Base.metadata,
        Column("id", Integer, primary_key=True),
        Column("email", String, unique=True, index=True),
        Column("parent_id", ForeignKey("bare_parent.id")),
        positive,
        below_ten,
    )

    async def insert_invalid(value):
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(child.insert().values(id=value))

    def drop_positive(sync_connection):
        operations = Operations(MigrationContext.configure(sync_connection))
        operations.drop_constraint(operations.f(str(positive.name)), child.name, type_="check")

    try:
        assert positive.name and below_ten.name and positive.name != below_ten.name
        await connection.run_sync(parent.create)
        await connection.run_sync(child.create)
        await connection.execute(child.insert().values(id=5))
        await insert_invalid(-1)
        await insert_invalid(10)
        await connection.run_sync(drop_positive)
        await connection.execute(child.insert().values(id=-1))
        await insert_invalid(10)
    finally:
        Base.metadata.remove(child)
        Base.metadata.remove(parent)


@pytest.mark.spec("Declarative base", "An unnamed check can be created and removed")
@pytest.mark.parametrize("sql", [False, True], ids=["online", "offline"])
def test_alembic_applies_the_base_naming_convention(empty_database, tmp_path, sql):
    positive = CheckConstraint("id > 0")
    metadata = MetaData(naming_convention=Base.metadata.naming_convention)
    Table("migration_checks", metadata, Column("id", Integer), positive)
    assert positive.name is not None

    empty_database.set_main_option("version_locations", str(tmp_path))
    (tmp_path / "create_checks.py").write_text(
        """\
from alembic import op
from sqlalchemy import CheckConstraint, Column, Integer

revision = "create_checks"
down_revision = None


def upgrade():
    op.create_table(
        "migration_checks",
        Column("id", Integer),
        CheckConstraint("id > 0"),
        CheckConstraint("id < 10"),
    )
"""
    )
    (tmp_path / "drop_check.py").write_text(
        f"""\
from alembic import op

revision = "drop_check"
down_revision = "create_checks"


def upgrade():
    op.drop_constraint(op.f({str(positive.name)!r}), "migration_checks", type_="check")
"""
    )
    if sql:
        empty_database.output_buffer = io.StringIO()
        command.upgrade(empty_database, "head", sql=True)
        ddl = empty_database.output_buffer.getvalue()
        assert f"CONSTRAINT {positive.name} CHECK (id > 0)" in ddl
        assert f"DROP CONSTRAINT {positive.name}" in ddl
        return

    command.upgrade(empty_database, "create_checks")
    url = make_url(empty_database.attributes["database_url"]).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False), autocommit=True) as connection:
        statement = "INSERT INTO migration_checks VALUES (%s)"
        connection.execute(statement, (5,))
        for value in (-1, 10):
            with pytest.raises(psycopg.errors.CheckViolation):
                connection.execute(statement, (value,))

        command.upgrade(empty_database, "head")

        connection.execute(statement, (-1,))
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(statement, (10,))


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
