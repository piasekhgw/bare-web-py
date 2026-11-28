"""The engine and sessions of the application database."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.capabilities.database.config import get_settings

engine = create_async_engine(get_settings().database_url, pool_pre_ping=True, hide_parameters=True)

# expire_on_commit=False: records stay readable after commit (no lazy reloads,
# which async sessions cannot do implicitly). Tests rebind it to a connection
# whose transaction is rolled back (tests/conftest.py).
Session = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with Session() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
