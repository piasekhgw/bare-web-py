"""Alembic environment: runs migrations/versions/ against DATABASE_URL with the
sync psycopg driver. Migrations are written by hand (no autogenerate) and only
by the `database` capability, which owns the whole schema."""

from alembic import context
from sqlalchemy import create_engine

from app.capabilities.database.config import get_settings
from app.capabilities.database.models import Base

# tests/conftest.py passes the test database's URL; the `alembic` CLI uses the settings.
database_url: str = context.config.attributes.get("database_url") or get_settings().database_url

if context.is_offline_mode():
    context.configure(url=database_url, literal_binds=True, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
