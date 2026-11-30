import pytest
from pydantic import ValidationError

from app.capabilities import mail
from app.capabilities.mail import delivery
from app.capabilities.mail.config import MailSettings

PRODUCTION = {"app_env": "production", "app_domain": "example.com", "mail_from": "app@example.com"}


class FakeSMTP:
    """Records the conversation instead of connecting to an SMTP server."""

    sessions: list[FakeSMTP] = []

    def __init__(self, host: str, port: int) -> None:
        self.address = (host, port)
        self.calls: list[tuple] = []
        FakeSMTP.sessions.append(self)

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *_: object) -> None:
        self.calls.append(("quit",))

    def starttls(self) -> None:
        self.calls.append(("starttls",))

    def login(self, username: str, password: str) -> None:
        self.calls.append(("login", username, password))

    def send_message(self, email) -> None:
        self.calls.append(("send", email["To"]))


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sessions.clear()
    monkeypatch.setattr(delivery.smtplib, "SMTP", FakeSMTP)
    return FakeSMTP.sessions


def use_settings(monkeypatch, **values) -> None:
    settings = MailSettings(**values)
    monkeypatch.setattr(delivery, "get_settings", lambda: settings)


@pytest.mark.spec("Sending", "Test outbox")
async def test_test_outbox(outbox):
    await mail.send(to="ada@example.com", subject="Hello", body="Welcome")

    [email] = outbox
    assert email["From"] == "app@localhost"
    assert email["To"] == "ada@example.com"
    assert email["Subject"] == "Hello"
    assert email.get_content().strip() == "Welcome"


@pytest.mark.spec("Sending", "Development prints")
async def test_development_prints(monkeypatch, capsys, outbox, smtp):
    use_settings(monkeypatch, app_env="development", app_domain="localhost:8000", mail_from="sender@example.com")
    link = f"{mail.base_url()}/reset-password?token={'x' * 43}"
    body = f"Witaj, Łucjo!\n\n{link}"

    await mail.send(to="ada@example.com", subject="Reset hasła", body=body)

    printed = capsys.readouterr().out
    assert printed.splitlines() == [
        "From: sender@example.com",
        "To: ada@example.com",
        "Subject: Reset hasła",
        "",
        "Witaj, Łucjo!",
        "",
        link,
    ]
    assert outbox == []
    assert smtp == []


@pytest.mark.spec("Sending", "Production SMTP")
async def test_production_smtp(monkeypatch, smtp):
    use_settings(monkeypatch, **PRODUCTION, smtp_address="smtp.example.com")
    await mail.send(to="ada@example.com", subject="Hello", body="Welcome")

    use_settings(monkeypatch, **PRODUCTION, smtp_address="smtp.example.com", smtp_username="u", smtp_password="p")
    await mail.send(to="bob@example.com", subject="Hello", body="Welcome")

    anonymous, authenticated = smtp
    assert anonymous.address == ("smtp.example.com", 587)
    assert anonymous.calls == [("starttls",), ("send", "ada@example.com"), ("quit",)]
    assert authenticated.calls == [("starttls",), ("login", "u", "p"), ("send", "bob@example.com"), ("quit",)]


@pytest.mark.spec("Sending", "Production without an SMTP server")
async def test_production_without_smtp_server(monkeypatch, smtp):
    use_settings(monkeypatch, **PRODUCTION)

    with pytest.raises(RuntimeError, match="SMTP_ADDRESS"):
        await mail.send(to="ada@example.com", subject="Hello", body="Welcome")
    assert smtp == []


@pytest.mark.spec("Links", "Development link")
def test_development_link(monkeypatch):
    use_settings(monkeypatch, app_env="development", app_domain="localhost:8000")

    assert mail.base_url() == "http://localhost:8000"


@pytest.mark.spec("Links", "Production link")
def test_production_link(monkeypatch):
    use_settings(monkeypatch, **PRODUCTION)

    assert mail.base_url() == "https://example.com"


@pytest.mark.spec("Production settings", "Missing production settings")
def test_missing_production_settings(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APP_DOMAIN", raising=False)
    monkeypatch.delenv("MAIL_FROM", raising=False)

    with pytest.raises(ValidationError, match="APP_DOMAIN, MAIL_FROM must be set when APP_ENV=production"):
        MailSettings()
