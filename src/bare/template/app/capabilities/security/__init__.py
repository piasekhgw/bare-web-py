"""Capability `security`: the current account of the signed cookie session and
CSRF protection for HTML forms (one random token per session).

Forms send the token in a hidden `_csrf` field, htmx requests may send it in
the X-CSRF-Token header:

    h.input(type="hidden", name="_csrf", value=csrf_token(request))

    @router.post("/checkout", dependencies=[Depends(require_csrf)])

Endpoints called by other servers (webhooks) or JSON APIs with tokens do not
use cookies for authentication and so need no CSRF token.
"""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request

__all__ = ["CurrentAccountId", "csrf_token", "current_account_id", "require_csrf"]

CSRF_SESSION_KEY = "_csrf"
CSRF_FIELD = "_csrf"
CSRF_HEADER = "x-csrf-token"
ACCOUNT_SESSION_KEY = "account_id"


async def current_account_id(request: Request) -> int | None:
    """The id of the signed-in account, or None."""
    account_id = request.session.get(ACCOUNT_SESSION_KEY)
    return account_id if isinstance(account_id, int) else None


CurrentAccountId = Annotated[int | None, Depends(current_account_id)]


def csrf_token(request: Request) -> str:
    token = request.session.get(CSRF_SESSION_KEY)
    if not isinstance(token, str):
        token = request.session[CSRF_SESSION_KEY] = secrets.token_urlsafe(32)
    return token


async def require_csrf(request: Request) -> None:
    """Answers 403 unless the request carries the session's token."""
    expected = request.session.get(CSRF_SESSION_KEY)
    sent = request.headers.get(CSRF_HEADER)
    if sent is None:
        sent = (await request.form()).get(CSRF_FIELD)
    if not (isinstance(expected, str) and isinstance(sent, str) and secrets.compare_digest(sent, expected)):
        raise HTTPException(status_code=403)
