"""Outgoing e-mail (e.g. password reset links).

    test:        kept in `outbox`
    development: printed to stdout
    production:  sent over SMTP (SMTP_* settings)
"""

import asyncio
import smtplib
from email.message import EmailMessage

from app.config import get_settings

# Messages delivered in tests (APP_ENV=test); tests clear it themselves.
outbox: list[EmailMessage] = []


def message(*, to: str, subject: str, body: str) -> EmailMessage:
    email = EmailMessage()
    email["From"] = get_settings().mail_from
    email["To"] = to
    email["Subject"] = subject
    email.set_content(body)
    return email


async def deliver(email: EmailMessage) -> None:
    match get_settings().app_env:
        case "test":
            outbox.append(email)
        case "production":
            await asyncio.to_thread(_send_over_smtp, email)
        case _:
            print(email, flush=True)


def _send_over_smtp(email: EmailMessage) -> None:
    settings = get_settings()
    if not settings.smtp_address:
        raise RuntimeError("SMTP_ADDRESS must be set to send e-mail in production")
    with smtplib.SMTP(settings.smtp_address, settings.smtp_port) as smtp:
        smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(email)
