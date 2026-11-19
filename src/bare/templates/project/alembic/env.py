"""Alembic environment: runs alembic/versions/ against DATABASE_URL with the
sync psycopg driver. Migrations are written by hand (no autogenerate): every
module owns its tables and its models, and its migrations ship with it."""

from alembic import context
from sqlalchemy import create_engine

from app.config import get_settings

# tests/conftest.py passes the test database's URL; the `alembic` CLI uses the settings.
database_url = context.config.attributes.get("database_url") or get_settings().database_url

if context.is_offline_mode():
    context.configure(url=database_url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
