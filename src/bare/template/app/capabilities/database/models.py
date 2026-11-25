"""Every SQLAlchemy model of the application: the `database` capability owns the
whole schema. Declare models on `Base` and re-export them from __init__.py;
write their tables in a migration (migrations/versions/, by hand).

An `updated_at` column is maintained by the set_updated_at() trigger function:

    CREATE TRIGGER set_updated_at BEFORE UPDATE ON <table>
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Deterministic constraint names, so migrations can refer to them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
