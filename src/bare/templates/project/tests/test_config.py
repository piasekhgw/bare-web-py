from typing import ClassVar

import pytest
from pydantic import ValidationError

from app.config import BaseAppSettings, Settings


class ExampleSettings(BaseAppSettings):
    required_in_production: ClassVar[tuple[str, ...]] = ("bare_test_setting",)

    bare_test_setting: str = "fallback"


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("BARE_TEST_SETTING", "set")

    assert ExampleSettings().bare_test_setting == "set"


def test_development_defaults_apply_outside_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("BARE_TEST_SETTING", raising=False)

    assert ExampleSettings().bare_test_setting == "fallback"


def test_required_settings_must_be_set_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("BARE_TEST_SETTING", raising=False)

    with pytest.raises(ValidationError, match="BARE_TEST_SETTING must be set when APP_ENV=production"):
        ExampleSettings()


def test_database_url_uses_psycopg(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://user@db.example.com/app")

    assert Settings().database_url == "postgresql+psycopg://user@db.example.com/app"
