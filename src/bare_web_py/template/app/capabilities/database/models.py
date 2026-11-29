"""Every SQLAlchemy model of the application: the `database` capability owns the
whole schema. Declare models on `Base` and re-export them from __init__.py;
write their tables in a migration (migrations/versions/, by hand).

An `updated_at` column is maintained by the set_updated_at() trigger function:

    CREATE TRIGGER set_updated_at BEFORE UPDATE ON <table>
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()
"""

from hashlib import sha256
from typing import cast

from sqlalchemy import CheckConstraint, Constraint, MetaData, Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase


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
