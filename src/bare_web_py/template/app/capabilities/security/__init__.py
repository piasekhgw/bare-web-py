"""Capability `security`: CSRF protection for HTML forms (one token per session).

Forms send the token in a hidden `_csrf` field, htmx requests may send it in
the X-CSRF-Token header:

    h.input(type="hidden", name="_csrf", value=csrf_token(request))

    @router.post("/checkout", dependencies=[Depends(require_csrf)])

Endpoints called by other servers (webhooks) or JSON APIs with tokens do not
use cookies for authentication and so need no CSRF token.
"""

import secrets

from fastapi import HTTPException, Request

__all__ = ["csrf_token", "require_csrf"]

CSRF_SESSION_KEY = "_csrf"
CSRF_FIELD = "_csrf"
CSRF_HEADER = "x-csrf-token"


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
    if not (
        isinstance(expected, str)
        and isinstance(sent, str)
        and sent.isascii()
        and secrets.compare_digest(sent, expected)
    ):
        raise HTTPException(status_code=403)
