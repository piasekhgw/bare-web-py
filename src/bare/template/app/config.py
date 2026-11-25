"""Settings of the bootstrap code, read from environment variables (pydantic-settings).

    from app.config import get_settings
    get_settings().session_secret

Modules never import bootstrap code: a capability that needs settings declares
its own pydantic-settings class (e.g. app/capabilities/database/config.py).
"""

from functools import cache
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """A field is read from the environment variable of the same name in upper
    case. The session secret keeps its development default outside production
    only: in production a missing one fails at startup."""

    app_env: Literal["development", "test", "production"] = "development"
    # Signs the session cookie (at least 64 bytes).
    session_secret: str = "development-only-session-secret-" * 2

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @model_validator(mode="after")
    def _require_in_production(self) -> Self:
        if self.is_production and "session_secret" not in self.model_fields_set:
            raise ValueError("SESSION_SECRET must be set when APP_ENV=production")
        return self


@cache
def get_settings() -> Settings:
    return Settings()
