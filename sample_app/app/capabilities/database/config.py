"""Database settings, read from environment variables (pydantic-settings).

`bare-web-py init` rewrites NAME; the local database names derive from it.
"""

from functools import cache
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

NAME = "sample_app"


def default_database_url(app_env: str) -> str:
    """Local database URL for an environment, e.g. ".../my_app_development".
    Production (and any non-local setup) sets DATABASE_URL instead."""
    return f"postgresql+psycopg://localhost/{NAME.replace('-', '_')}_{app_env}"


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True)
    app_env: Literal["development", "test", "production"] = "development"
    # Defaults to default_database_url(app_env); always uses the psycopg 3
    # driver, which SQLAlchemy uses both async (the app) and sync (Alembic).
    database_url: str = ""

    @model_validator(mode="after")
    def _normalize_database_url(self) -> Self:
        url = self.database_url or default_database_url(self.app_env)
        scheme, separator, connection = url.partition("://")
        if not separator or scheme.partition("+")[0] not in {"postgres", "postgresql"}:
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        self.database_url = f"postgresql+psycopg://{connection}"
        return self


@cache
def get_settings() -> DatabaseSettings:
    return DatabaseSettings()
