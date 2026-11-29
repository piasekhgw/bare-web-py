import htpy as h
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.capabilities.auth_session import end_session, start_session
from app.capabilities.database import Account, SessionDep
from app.capabilities.security import require_csrf
from app.features.accounts.services.fields import (
    field,
    hash_password,
    normalize_email,
    valid_new_password,
    verify_password,
)
from app.features.accounts.services.limits import address_limit, source_limit
from app.features.accounts.services.recovery import current_grant, deliver_grant, replace_password, token_digest
from app.features.accounts.views import NO_STORE, RESET_HEADERS, form, invalid_link, page

__all__ = ["router"]

router = APIRouter()


def _throttled(path: str, seconds: int) -> HTMLResponse:
    response = page(path, h.p["Too many requests. Please try again later."], status=429)
    response.headers["Retry-After"] = str(seconds)
    return response


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request) -> HTMLResponse:
    return form(request, "/register")


@router.post("/register", dependencies=[Depends(require_csrf)])
async def register(request: Request, session: SessionDep) -> Response:
    retry = await source_limit(session, request, "/register")
    if retry is not None:
        return _throttled("/register", retry)
    data = await request.form()
    email = normalize_email(field(data, "email"))
    password = field(data, "password")
    if email is None or not valid_new_password(password):
        return form(
            request, "/register", error="Enter a valid email address and a password of 15–128 characters.", status=422
        )
    await session.execute(
        insert(Account)
        .values(email=email, password_hash=await hash_password(password))
        .on_conflict_do_nothing(index_elements=[Account.email])
    )
    await session.commit()
    return RedirectResponse("/login", status_code=303, headers=NO_STORE)


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> HTMLResponse:
    return form(request, "/login")


@router.post("/login", dependencies=[Depends(require_csrf)])
async def login(request: Request, session: SessionDep) -> Response:
    retry = await source_limit(session, request, "/login")
    if retry is not None:
        return _throttled("/login", retry)
    data = await request.form()
    email = normalize_email(field(data, "email"))
    password = field(data, "password")
    if email is None or not password:
        return form(request, "/login", error="Enter a valid email address and your password.", status=422)
    retry = await address_limit(session, "/login", email)
    if retry is not None:
        return _throttled("/login", retry)
    account = await session.scalar(select(Account).where(Account.email == email).with_for_update())
    verified = await verify_password(password, account.password_hash if account is not None else None)
    if account is None or not verified:
        return form(request, "/login", error="Invalid email address or password.", status=401)
    await start_session(request, session, account.id)
    return RedirectResponse("/posts", status_code=303, headers=NO_STORE)


@router.post("/logout", dependencies=[Depends(require_csrf)])
async def logout(request: Request, session: SessionDep) -> RedirectResponse:
    await end_session(request, session)
    return RedirectResponse("/login", status_code=303, headers=NO_STORE)


@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request) -> HTMLResponse:
    return form(request, "/forgot-password")


@router.post("/forgot-password", dependencies=[Depends(require_csrf)])
async def forgot_password(request: Request, session: SessionDep, background_tasks: BackgroundTasks) -> HTMLResponse:
    retry = await source_limit(session, request, "/forgot-password")
    if retry is not None:
        return _throttled("/forgot-password", retry)
    email = normalize_email(field(await request.form(), "email"))
    if email is None:
        return form(request, "/forgot-password", error="Enter a valid email address.", status=422)
    if await address_limit(session, "/forgot-password", email) is None:
        background_tasks.add_task(deliver_grant, email)
    return page("/forgot-password", h.p["If the account exists, a password reset link will be sent."])


@router.get("/reset-password", response_class=HTMLResponse)
async def reset_password_page(request: Request, session: SessionDep) -> HTMLResponse:
    tokens = request.query_params.getlist("token")
    if len(tokens) != 1 or (digest := token_digest(tokens[0])) is None or await current_grant(session, digest) is None:
        return invalid_link()
    return form(request, "/reset-password", token=tokens[0])


@router.post("/reset-password", dependencies=[Depends(require_csrf)])
async def reset_password(request: Request, session: SessionDep) -> Response:
    retry = await source_limit(session, request, "/reset-password")
    if retry is not None:
        return _throttled("/reset-password", retry)
    data = await request.form()
    token = field(data, "token")
    digest = token_digest(token)
    if digest is None or await current_grant(session, digest) is None:
        return invalid_link()
    password = field(data, "password")
    if not valid_new_password(password):
        return form(request, "/reset-password", token=token, error="Enter a password of 15–128 characters.", status=422)
    if not await replace_password(request, session, digest, password):
        return invalid_link()
    return RedirectResponse("/login", status_code=303, headers=RESET_HEADERS)
