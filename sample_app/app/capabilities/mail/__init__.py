"""Capability `mail`: outgoing e-mail (e.g. password reset links).

    from app.capabilities.mail import base_url, send
    await send(to=email, subject="Reset", body=f"{base_url()}/reset?key=...")

    test:        kept in `outbox`
    development: printed to stdout
    production:  sent over SMTP (SMTP_* settings)
"""

import asyncio
import smtplib
from email.message import EmailMessage

from app.capabilities.mail.config import get_settings

__all__ = ["base_url", "send"]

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
            print(
                f"From: {email['From']}\n"
                f"To: {email['To']}\n"
                f"Subject: {email['Subject']}\n\n"
                f"{email.get_content()}",
                end="",
                flush=True,
            )


async def send(*, to: str, subject: str, body: str) -> None:
    await deliver(message(to=to, subject=subject, body=body))


def base_url() -> str:
    """Scheme and host of links sent by e-mail; never taken from the request."""
    settings = get_settings()
    return f"{'https' if settings.app_env == 'production' else 'http'}://{settings.app_domain}"


def _send_over_smtp(email: EmailMessage) -> None:
    settings = get_settings()
    if not settings.smtp_address:
        raise RuntimeError("SMTP_ADDRESS must be set to send e-mail in production")
    with smtplib.SMTP(settings.smtp_address, settings.smtp_port) as smtp:
        smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(email)
