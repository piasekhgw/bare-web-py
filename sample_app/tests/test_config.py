import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_SECRET", "s" * 64)

    settings = Settings()

    assert settings.is_production
    assert settings.session_secret == "s" * 64


def test_development_default_applies_outside_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("SESSION_SECRET", raising=False)

    settings = Settings()

    assert not settings.is_production
    assert len(settings.session_secret) >= 64


def test_session_secret_must_be_set_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SESSION_SECRET", raising=False)

    with pytest.raises(ValidationError, match="SESSION_SECRET must be set when APP_ENV=production"):
        Settings()
