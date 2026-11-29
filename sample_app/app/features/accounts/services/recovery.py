import logging
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.auth_session import require_account_id
from app.capabilities.database import Account, AuthSession, PasswordResetGrant, Session
from app.capabilities.mail import base_url, send
from app.features.accounts.services.fields import hash_password

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
logger = logging.getLogger(__name__)


def token_digest(token: str) -> str | None:
    if _TOKEN.fullmatch(token):
        return sha256(token.encode("ascii")).hexdigest()
    return None


async def deliver_grant(email: str) -> None:
    try:
        async with Session() as session:
            account_id = await session.scalar(select(Account.id).where(Account.email == email).with_for_update())
            if account_id is None:
                return
            token = token_urlsafe(32)
            session.add(
                PasswordResetGrant(
                    token_digest=sha256(token.encode("ascii")).hexdigest(),
                    account_id=account_id,
                    expires_at=datetime.now(UTC) + timedelta(minutes=30),
                )
            )
            await session.commit()
        link = f"{base_url()}/reset-password?token={token}"
        await send(to=email, subject="Reset your password", body=f"Reset your password: {link}\n")
    except Exception as exc:
        # Background failures cannot affect the acknowledgement. SMTP and database
        # diagnostics can contain delivery credentials, recipients, or link contents.
        logger.error("Password recovery failed (%s)", type(exc).__name__)


async def current_grant(session: AsyncSession, digest: str) -> PasswordResetGrant | None:
    return await session.scalar(
        select(PasswordResetGrant).where(
            PasswordResetGrant.token_digest == digest,
            PasswordResetGrant.expires_at > datetime.now(UTC),
        )
    )


async def replace_password(request: Request, session: AsyncSession, digest: str, password: str) -> bool:
    account = await session.scalar(
        select(Account)
        .join(PasswordResetGrant, PasswordResetGrant.account_id == Account.id)
        .where(PasswordResetGrant.token_digest == digest)
        .with_for_update(of=Account)
    )
    if account is None or await current_grant(session, digest) is None:
        return False
    new_hash = await hash_password(password)
    if await current_grant(session, digest) is None:
        return False
    try:
        active_account_id = await require_account_id(request, session)
    except HTTPException:
        # The session capability redirects when the credential has no active account.
        active_account_id = None
    account.password_hash = new_hash
    await session.execute(delete(AuthSession).where(AuthSession.account_id == account.id))
    await session.execute(delete(PasswordResetGrant).where(PasswordResetGrant.account_id == account.id))
    await session.commit()
    if active_account_id == account.id:
        request.session.clear()
    return True
