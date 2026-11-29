from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter, FastAPI, Request
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware

from app.capabilities.auth_session import end_session, require_account_id, start_session
from app.capabilities.database import Account, AuthSession, Session, get_session
from app.capabilities.ui import APP_NAME
from app.features.profile import routes

EMAIL = "first&last@example.com"
OTHER_EMAIL = "other@example.com"


@pytest.fixture
async def profile_session():
    async with Session() as outer:
        connection = await outer.connection()
        async with AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as session:
            yield session
        await outer.rollback()


@pytest.fixture
async def accounts(profile_session):
    accounts = [
        Account(id=uuid4(), email=EMAIL, password_hash="first-private-hash"),
        Account(id=uuid4(), email=OTHER_EMAIL, password_hash="second-private-hash"),
    ]
    profile_session.add_all(accounts)
    await profile_session.commit()
    return accounts


@pytest.fixture
async def profile_client(profile_session):
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key=uuid4().hex)
    assert routes.__all__ == ["router"]
    assert isinstance(routes.router, APIRouter)
    app.include_router(routes.router)

    async def supplied_session():
        return profile_session

    app.dependency_overrides[get_session] = supplied_session

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield app, client


@pytest.fixture
async def signed_in(profile_client, profile_session, accounts):
    app, client = profile_client
    account = accounts[0]

    @app.post("/test-sign-in")
    async def sign_in(request: Request):
        await profile_session.scalar(select(Account.id).where(Account.id == account.id).with_for_update())
        await start_session(request, profile_session, account.id)
        return request.session["session_token"]

    response = await client.post("/test-sign-in")
    assert response.status_code == 200
    return response.json()


@pytest.fixture
async def statements(profile_session):
    connection = await profile_session.connection()
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", record)


def assert_sign_in_redirect(response, accounts):
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    for account in accounts:
        for value in (account.email, str(account.id), account.password_hash):
            assert value not in response.text


@pytest.mark.spec("Profile requires a current account", "A request without a current session redirects to sign-in")
@pytest.mark.parametrize("kind", ["missing", "malformed", "expired", "revoked"])
async def test_unusable_credential(profile_client, profile_session, accounts, signed_in, statements, kind):
    _, client = profile_client
    if kind == "missing":
        client.cookies.clear()
    elif kind == "malformed":
        client.cookies.set("session", "invalid-cookie", domain="testserver.local", path="/")
    elif kind == "expired":
        stored = await profile_session.get(AuthSession, sha256(signed_in.encode()).hexdigest())
        assert stored is not None
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await profile_session.commit()
    else:
        request = Request({"type": "http", "session": {"session_token": signed_in}})
        await end_session(request, profile_session)

    statements.clear()
    response = await client.get("/profile")

    assert_sign_in_redirect(response, accounts)
    assert signed_in not in response.text
    assert all("FROM accounts" not in statement for statement in statements)


@pytest.mark.spec("Profile requires a current account", "A missing account redirects to sign-in")
async def test_missing_account(profile_client, accounts):
    app, client = profile_client
    # A concurrent deletion can remove the account after identity resolution.
    app.dependency_overrides[require_account_id] = uuid4
    response = await client.get("/profile")

    assert_sign_in_redirect(response, accounts)


@pytest.mark.spec("Display the signed-in account email", "A signed-in user sees their stored email")
@pytest.mark.parametrize("include_other_account", [False, True])
async def test_current_email(profile_client, profile_session, accounts, signed_in, statements, include_other_account):
    _, client = profile_client
    cookie = client.cookies["session"]
    account_columns = select(Account.id, Account.email, Account.password_hash).order_by(Account.id)
    session_columns = select(AuthSession.token_digest, AuthSession.account_id, AuthSession.expires_at)
    before_accounts = (await profile_session.execute(account_columns)).all()
    before_sessions = (await profile_session.execute(session_columns)).all()
    assert before_sessions
    statements.clear()

    params = {"account_id": str(accounts[1].id)} if include_other_account else {}
    response = await client.get("/profile", params=params)

    assert response.status_code == 200
    assert "first&amp;last@example.com" in response.text
    assert OTHER_EMAIL not in response.text
    for account in accounts:
        assert str(account.id) not in response.text
        assert account.password_hash not in response.text
    for secret in (signed_in, cookie, sha256(signed_in.encode()).hexdigest()):
        assert secret not in response.text

    profile_reads = [statement for statement in statements if "FROM accounts" in statement]
    assert len(profile_reads) == 1
    assert profile_reads[0].split()[:2] == ["SELECT", "accounts.email"]
    assert "WHERE accounts.id =" in profile_reads[0]
    assert client.cookies["session"] == cookie
    assert (await profile_session.execute(account_columns)).all() == before_accounts
    assert (await profile_session.execute(session_columns)).all() == before_sessions


@pytest.mark.spec("Render private profile HTML", "The profile uses private HTML and links back to posts")
async def test_private_html(profile_client, signed_in):
    _, client = profile_client
    response = await client.get("/profile", headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert f"<title>Profile · {APP_NAME}</title>" in response.text
    assert 'href="/static/app.css"' in response.text
    assert 'hx-history="false"' in response.text
    assert "<h1>Profile</h1>" in response.text
    assert "<dt>Email</dt><dd>first&amp;last@example.com</dd>" in response.text
    assert EMAIL not in response.text
    assert '<a href="/posts" hx-boost="false">Back to posts</a>' in response.text
