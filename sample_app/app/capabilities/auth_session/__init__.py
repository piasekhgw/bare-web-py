"""Issue, resolve, and revoke browser session credentials."""

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.database import AuthSession, SessionDep

__all__ = ["AccountIdDep", "end_session", "require_account_id", "start_session"]

_COOKIE_KEY = "session_token"
_TOKEN_BYTES = 32
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
_LIFETIME = timedelta(hours=24)


def _presented_digest(request: Request) -> str | None:
    token = request.session.get(_COOKIE_KEY)
    if isinstance(token, str) and _TOKEN_PATTERN.fullmatch(token):
        return sha256(token.encode("ascii")).hexdigest()
    return None


async def start_session(request: Request, session: AsyncSession, account_id: UUID) -> None:
    """Rotate the browser credential while the caller holds the verified account's row lock."""
    previous_digest = _presented_digest(request)
    if previous_digest is not None:
        await session.execute(delete(AuthSession).where(AuthSession.token_digest == previous_digest))
    token = token_urlsafe(_TOKEN_BYTES)
    session.add(
        AuthSession(
            token_digest=sha256(token.encode("ascii")).hexdigest(),
            account_id=account_id,
            expires_at=datetime.now(UTC) + _LIFETIME,
        )
    )
    await session.commit()
    request.session.clear()
    request.session[_COOKIE_KEY] = token


async def require_account_id(request: Request, session: SessionDep) -> UUID:
    """Resolve the current browser credential in the request's database session."""
    digest = _presented_digest(request)
    if digest is not None:
        account_id = await session.scalar(
            select(AuthSession.account_id).where(
                AuthSession.token_digest == digest,
                AuthSession.expires_at > datetime.now(UTC),
            )
        )
        if account_id is not None:
            return account_id
    raise HTTPException(status_code=303, headers={"Location": "/login"})


AccountIdDep = Annotated[UUID, Depends(require_account_id)]


async def end_session(request: Request, session: AsyncSession) -> None:
    """Revoke the presented browser credential before clearing its cookie state."""
    digest = _presented_digest(request)
    if digest is not None:
        await session.execute(delete(AuthSession).where(AuthSession.token_digest == digest))
        await session.commit()
    request.session.clear()
