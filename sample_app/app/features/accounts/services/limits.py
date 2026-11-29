from datetime import UTC, datetime, timedelta
from hashlib import sha256
from math import ceil

from fastapi import Request
from sqlalchemy import DateTime, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.database import AuthRateWindow, AuthSession, PasswordResetGrant

_SOURCE_LIMITS = {
    "/register": (10, 3600),
    "/login": (50, 900),
    "/forgot-password": (20, 3600),
    "/reset-password": (30, 900),
}


async def _reserve(
    session: AsyncSession, namespace: str, key: str, allowance: int, seconds: int, now: datetime
) -> int | None:
    start = datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, UTC)
    end = start + timedelta(seconds=seconds)
    statement = insert(AuthRateWindow).values(
        key_digest=sha256(f"accounts:{namespace}:{key}".encode()).hexdigest(),
        window_start=start,
        expires_at=end,
        count=1,
    )
    count = await session.scalar(
        statement.on_conflict_do_update(
            index_elements=[AuthRateWindow.key_digest, AuthRateWindow.window_start],
            set_={"count": AuthRateWindow.count + 1},
            where=AuthRateWindow.count < allowance,
        ).returning(AuthRateWindow.count)
    )
    await session.commit()
    return None if count is not None else ceil((end - now).total_seconds())


async def source_limit(session: AsyncSession, request: Request, path: str) -> int | None:
    now = (await session.execute(select(func.clock_timestamp(type_=DateTime(timezone=True))))).scalar_one()
    await session.execute(delete(AuthRateWindow).where(AuthRateWindow.expires_at <= now))
    await session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    await session.execute(delete(PasswordResetGrant).where(PasswordResetGrant.expires_at <= now))
    client = request.client
    allowance, seconds = _SOURCE_LIMITS[path]
    return await _reserve(session, f"{path}:source", client.host if client else "", allowance, seconds, now)


async def address_limit(session: AsyncSession, path: str, email: str) -> int | None:
    now = (await session.execute(select(func.clock_timestamp(type_=DateTime(timezone=True))))).scalar_one()
    allowance, seconds = (10, 900) if path == "/login" else (3, 3600)
    return await _reserve(session, f"{path}:address", email, allowance, seconds, now)
