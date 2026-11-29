"""Capability `database`: the whole schema of the application (SQLAlchemy models
in models.py, Alembic migrations in migrations/) and session access.

    from app.capabilities.database import Session, SessionDep

    async with Session() as session:
        note = await session.get(Note, note_id)

or, in a route, `session: SessionDep`. Consumers write SQLAlchemy queries
directly; only the `database` task changes models or migrations.
"""

from app.capabilities.database.models import Account, AuthRateWindow, AuthSession, Base, PasswordResetGrant, Post
from app.capabilities.database.session import Session, SessionDep, get_session

__all__ = [
    "Account",
    "AuthRateWindow",
    "AuthSession",
    "Base",
    "PasswordResetGrant",
    "Post",
    "Session",
    "SessionDep",
    "get_session",
]
