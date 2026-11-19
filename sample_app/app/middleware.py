"""ASGI middleware of the Host (added in main.py), for every response: the
Host's, every module's and the static files."""

import re
import sys
import time

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}

# Query parameters masked in the request log: every name containing one of
# these words (key also covers api_key, token covers access_token, ...).
FILTERED_PARAMS = ("key", "token", "code", "password", "passwd", "secret", "signature", "otp", "session")
FILTERED_PARAM_PATTERN = re.compile(rf"""([?&][^=&\s"]*(?:{"|".join(FILTERED_PARAMS)})[^=&\s"]*=)[^&\s"]*""", re.I)


class SecurityHeadersMiddleware:
    """Adds SECURITY_HEADERS to every response that did not set them itself."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def request_log_line(scope: Scope, status: int | None, duration: float) -> str:
    """Method, path, query string (secret values masked), status and duration;
    never the client address or a request body."""
    query = scope["query_string"].decode("latin-1")
    target = scope["path"] + (f"?{query}" if query else "")
    line = f'"{scope["method"]} {target} HTTP/{scope["http_version"]}" {status or "-"} {duration:.4f}'
    return FILTERED_PARAM_PATTERN.sub(r"\1[FILTERED]", line)


class RequestLogMiddleware:
    """One line per request on stdout (all environments but test). It replaces
    Uvicorn's access log (turned off in main.py), which shows client addresses
    and unmasked query strings, e.g. the key of a password reset link."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Routing updates the scope in place; log the request as received.
        request_scope = dict(scope)
        start, status = time.perf_counter(), None

        async def send_and_record(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_record)
        finally:
            print(request_log_line(request_scope, status, time.perf_counter() - start), file=sys.stdout, flush=True)
