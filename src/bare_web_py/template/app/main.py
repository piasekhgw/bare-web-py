"""Bootstrap: creates the FastAPI app, adds the middleware and includes the
routers of the features registered in app/entrypoints.py.

    uv run fastapi dev    # development, reloads on changes
    uv run fastapi run    # production
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError
from starlette.middleware.sessions import SessionMiddleware

from app import entrypoints
from app.access import check_access
from app.capabilities.ui import not_found_page
from app.config import get_settings
from app.middleware import RequestLogMiddleware, SecurityHeadersMiddleware

ROOT = Path(__file__).parent

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # RequestLogMiddleware logs every request instead (secrets masked, no client
    # addresses). Done at startup: the server configures logging after importing
    # this module, which would enable the logger again.
    logging.getLogger("uvicorn.access").disabled = True
    yield


app = FastAPI(
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
    # Run before every route: application-wide access rules (app/access.py).
    dependencies=[Depends(check_access)],
)

# Added last = outermost: RequestLog, then SecurityHeaders, then Session.
# Signed (not encrypted) cookie session, read through the `security`
# capability (values must round-trip via JSON).
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    same_site="lax",
    https_only=settings.is_production,
)
app.add_middleware(SecurityHeadersMiddleware)
if settings.app_env != "test":
    app.add_middleware(RequestLogMiddleware)


@app.exception_handler(DBAPIError)
async def database_error(_request: Request, exc: Exception) -> PlainTextResponse:
    # PostgreSQL diagnostics can include row values even with hidden SQL parameters.
    logging.getLogger(__name__).error("Database request failed (%s)", type(exc).__name__)
    return PlainTextResponse("Internal Server Error", status_code=500)


@app.exception_handler(404)
async def page_not_found(request: Request, exc: Exception) -> HTMLResponse:
    return HTMLResponse(str(not_found_page()), status_code=404)


# The compiled Tailwind CSS (app/capabilities/ui/app.css -> static/app.css).
app.mount("/static", StaticFiles(directory=ROOT.parent / "static", check_dir=False), name="static")

for router in entrypoints.ROUTERS:
    app.include_router(router)
