import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

ROOT = Path(__file__).parents[1]
VERSIONS = ROOT / "alembic" / "versions"


async def test_database_is_reachable(connection):
    assert await connection.scalar(text("SELECT 1")) == 1


def test_migration_filenames_start_with_utc_timestamps():
    for path in VERSIONS.glob("*.py"):
        assert re.fullmatch(r"\d{14}_[a-z0-9_]+\.py", path.name), (
            f"{path.name}: migrations must be named <YYYYMMDDHHMMSS>_<snake_case>.py "
            "(use uv run alembic revision -m snake_case_name)"
        )


def test_migrations_form_one_chain():
    scripts = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))

    assert len(scripts.get_heads()) == 1, "several heads: run uv run alembic merge heads -m merge_heads"
