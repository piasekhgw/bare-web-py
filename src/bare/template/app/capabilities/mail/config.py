"""Mail settings, read from environment variables (pydantic-settings)."""

from functools import cache
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings

# Keep their development defaults outside production only.
REQUIRED_IN_PRODUCTION = ("app_domain", "mail_from")


class MailSettings(BaseSettings):
    app_env: Literal["development", "test", "production"] = "development"
    # Host name in links sent by e-mail.
    app_domain: str = "localhost:8000"
    mail_from: str = "app@localhost"
    smtp_address: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    @model_validator(mode="after")
    def _require_in_production(self) -> Self:
        missing = [name.upper() for name in REQUIRED_IN_PRODUCTION if name not in self.model_fields_set]
        if self.app_env == "production" and missing:
            raise ValueError(f"{', '.join(missing)} must be set when APP_ENV=production")
        return self


@cache
def get_settings() -> MailSettings:
    return MailSettings()
