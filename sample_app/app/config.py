"""Settings of the Host, read from environment variables (pydantic-settings).

    from app.config import get_settings
    get_settings().session_secret

`bare new <app_name>` rewrites NAME; database names and page titles derive
from it. Modules keep their own settings in app/<module>/config.py, built on
BaseAppSettings.
"""

from functools import cache
from typing import ClassVar, Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings

NAME = "sample_app"


class BaseAppSettings(BaseSettings):
    """A field is read from the environment variable of the same name in upper
    case. Fields listed in `required_in_production` keep their development
    defaults outside production only: in production a missing one fails at
    startup, so secrets and domains never silently keep development values."""

    required_in_production: ClassVar[tuple[str, ...]] = ()

    app_env: Literal["development", "test", "production"] = "development"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @model_validator(mode="after")
    def _require_in_production(self) -> Self:
        missing = [name.upper() for name in self.required_in_production if name not in self.model_fields_set]
        if self.is_production and missing:
            raise ValueError(f"{', '.join(missing)} must be set when APP_ENV=production")
        return self


def default_database_url(app_env: str) -> str:
    """Local database URL for an environment, e.g. ".../my_app_development".
    Production (and any non-local setup) sets DATABASE_URL instead."""
    return f"postgresql+psycopg://localhost/{NAME.replace('-', '_')}_{app_env}"


class Settings(BaseAppSettings):
    required_in_production: ClassVar[tuple[str, ...]] = ("session_secret", "app_domain", "mail_from")

    # Defaults to default_database_url(app_env); always uses the psycopg 3
    # driver, which SQLAlchemy uses both async (the app) and sync (Alembic).
    database_url: str = ""
    # Signs the session cookie (at least 64 bytes).
    session_secret: str = "development-only-session-secret-" * 2
    # Host name in links sent by e-mail; never taken from the request.
    app_domain: str = "localhost:8000"
    mail_from: str = f"{NAME}@localhost"
    smtp_address: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    @model_validator(mode="after")
    def _normalize_database_url(self) -> Self:
        url = self.database_url or default_database_url(self.app_env)
        for scheme in ("postgres://", "postgresql://"):
            if url.startswith(scheme):
                url = "postgresql+psycopg://" + url.removeprefix(scheme)
        self.database_url = url
        return self

    @property
    def base_url(self) -> str:
        """Scheme and host of links sent by e-mail."""
        return f"{'https' if self.is_production else 'http'}://{self.app_domain}"


@cache
def get_settings() -> Settings:
    return Settings()
