"""The Host: creates the FastAPI app, adds the middleware and includes the
router of the Host's home page and of every module (app/<module>/router.py).

    uv run fastapi dev    # development, reloads on changes
    uv run fastapi run    # production
"""

import importlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.access import check_access
from app.config import get_settings
from app.middleware import RequestLogMiddleware, SecurityHeadersMiddleware
from app.ui import not_found_page

ROOT = Path(__file__).parent

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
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
    # Run before every route: Host-wide access rules (app/access.py).
    dependencies=[Depends(check_access)],
)

# Added last = outermost: RequestLog, then SecurityHeaders, then Session.
# Signed (not encrypted) cookie session shared with every module through
# request.session (values must round-trip via JSON).
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    same_site="lax",
    https_only=settings.is_production,
)
app.add_middleware(SecurityHeadersMiddleware)
if settings.app_env != "test":
    app.add_middleware(RequestLogMiddleware)


@app.exception_handler(404)
async def page_not_found(request: Request, exc: Exception) -> HTMLResponse:
    return HTMLResponse(str(not_found_page()), status_code=404)


# The compiled Tailwind CSS (app/ui/app.css -> static/app.css, see AGENTS.md).
app.mount("/static", StaticFiles(directory=ROOT.parent / "static", check_dir=False), name="static")

# Every router, in directory name order: `bare add` installs a module without
# editing this file, and removing app/<module>/ removes its routes.
for path in sorted(ROOT.glob("*/router.py")):
    app.include_router(importlib.import_module(f"app.{path.parent.name}.router").router)
