import base64
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from itsdangerous import TimestampSigner
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware

from app.capabilities.auth_session import AccountIdDep, end_session, require_account_id, start_session
from app.capabilities.database import Account, AuthSession, Session, get_session

COOKIE_SECRET = uuid4().hex


@pytest.fixture
async def db():
    async with Session() as outer:
        connection = await outer.connection()
        async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint") as session:
            yield session
        await outer.rollback()


@pytest.fixture
async def account_id(db):
    account_id = uuid4()
    db.add(Account(id=account_id, email=f"{account_id}@example.com", password_hash="test"))
    await db.commit()
    return account_id


def browser(state=None):
    return Request({"type": "http", "session": {} if state is None else state})


async def issue(request, db, account_id):
    assert await db.scalar(select(Account.id).where(Account.id == account_id).with_for_update()) == account_id
    assert await start_session(request, db, account_id) is None
    assert not db.in_transaction()
    return request.session.copy()


def digest(token):
    return sha256(token.encode("ascii")).hexdigest()


async def assert_redirect(request, db):
    with pytest.raises(HTTPException) as error:
        await require_account_id(request, db)
    assert error.value.status_code == 303
    assert error.value.headers == {"Location": "/login"}


@pytest.mark.spec("Issue a revocable session", "Sign-in rotates browser state")
async def test_rotation(db, account_id, protected_client):
    previous = await issue(browser(), db, account_id)
    protected_client.cookies.set("session", sign({**previous, "csrf_token": "previous-csrf"}))

    before = datetime.now(UTC)
    response = await protected_client.post("/start")
    after = datetime.now(UTC)

    assert response.status_code == 200
    cookie = response.cookies["session"]
    current = json.loads(base64.b64decode(TimestampSigner(COOKIE_SECRET).unsign(cookie)))

    token = current["session_token"]
    assert current == {"session_token": token}
    assert token != previous["session_token"]
    assert len(base64.urlsafe_b64decode(token + "=")) == 32
    stored = (await db.scalars(select(AuthSession).where(AuthSession.account_id == account_id))).one()
    assert stored.token_digest == digest(token)
    assert before + timedelta(hours=24) <= stored.expires_at <= after + timedelta(hours=24)
    await assert_redirect(browser(previous), db)


@pytest.mark.spec("Issue a revocable session", "Failure does not issue a cookie")
async def test_issue_commit_failure(db, account_id, monkeypatch):
    request = browser()
    await issue(request, db, account_id)
    request.session["csrf_token"] = "previous-csrf"
    previous = request.session.copy()
    assert await db.scalar(select(Account.id).where(Account.id == account_id).with_for_update()) == account_id

    failure = OperationalError(None, None, RuntimeError())

    async def fail_commit():
        await db.flush()
        assert request.session == previous
        raise failure

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(OperationalError) as error:
        await start_session(request, db, account_id)
    assert error.value is failure
    assert request.session == previous
    await db.rollback()
    assert await require_account_id(request, db) == account_id
    assert (await db.scalars(select(AuthSession).where(AuthSession.account_id == account_id))).one()


@pytest.fixture
async def protected_client(db, account_id):
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key=COOKIE_SECRET)

    async def supplied_session():
        return db

    app.dependency_overrides[get_session] = supplied_session

    @app.get("/protected")
    async def protected(account: AccountIdDep) -> UUID:
        return account

    @app.post("/start")
    async def start(request: Request) -> None:
        await issue(request, db, account_id)

    @app.post("/end")
    async def end(request: Request) -> None:
        assert await end_session(request, db) is None

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client


def sign(state):
    return TimestampSigner(COOKIE_SECRET).sign(base64.b64encode(json.dumps(state).encode())).decode()


@pytest.mark.spec("Resolve current identity", "A current session identifies its owner")
async def test_resolve_current(db, account_id, protected_client):
    state = await issue(browser(), db, account_id)
    token_digest = digest(state["session_token"])
    row = await db.get(AuthSession, token_digest)
    assert row is not None
    expires_at = row.expires_at
    transaction = db.get_transaction()
    protected_client.cookies.set("session", sign(state))
    response = await protected_client.get("/protected")

    assert response.status_code == 200
    assert response.json() == str(account_id)
    assert db.get_transaction() is transaction
    await db.refresh(row)
    assert row.expires_at == expires_at


@pytest.mark.spec("Resolve current identity", "An unusable session requires sign-in")
@pytest.mark.parametrize("kind", ["missing", "malformed", "wrong_type", "expired", "revoked", "invalid_signature"])
async def test_resolve_unusable(db, account_id, protected_client, kind):
    request = browser()
    state = await issue(request, db, account_id)
    cookie = sign(state)
    if kind == "missing":
        cookie = sign({"account_id": str(account_id)})
    elif kind == "malformed":
        cookie = sign({"session_token": "!" * 43})
    elif kind == "wrong_type":
        cookie = sign({"session_token": [state["session_token"]]})
    elif kind == "expired":
        row = await db.get(AuthSession, digest(state["session_token"]))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    elif kind == "revoked":
        await end_session(request, db)
    else:
        cookie += "invalid"
    protected_client.cookies.set("session", cookie)
    response = await protected_client.get("/protected")
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.spec("Revoke the browser session", "Logout invalidates the presented credential")
async def test_logout(db, account_id, protected_client):
    previous = await issue(browser(), db, account_id)
    other = browser(await issue(browser(), db, account_id))
    protected_client.cookies.set(
        "session", sign({**previous, "csrf_token": "previous-csrf"}), domain="testserver.local"
    )

    response = await protected_client.post("/end")

    assert response.status_code == 200
    assert "session" not in protected_client.cookies
    assert not db.in_transaction()
    await assert_redirect(browser(previous), db)
    assert await require_account_id(other, db) == account_id


@pytest.mark.spec("Revoke the browser session", "Logout invalidates the presented credential")
async def test_logout_commit_failure(db, account_id, monkeypatch):
    request = browser()
    await issue(request, db, account_id)
    previous = request.session.copy()
    failure = OperationalError(None, None, RuntimeError())

    async def fail_commit():
        assert request.session == previous
        raise failure

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(OperationalError) as error:
        await end_session(request, db)
    assert error.value is failure
    assert request.session == previous
    await db.rollback()
    assert await require_account_id(request, db) == account_id


@pytest.mark.spec("Revoke the browser session", "Missing and stale credentials are safe")
async def test_logout_missing_and_stale(db, account_id):
    request = browser()
    stale = await issue(request, db, account_id)
    other = browser(await issue(browser(), db, account_id))
    await end_session(request, db)

    for state in ({}, stale):
        request = browser({**state, "csrf_token": "previous-csrf"})
        await end_session(request, db)
        assert request.session == {}
        assert await require_account_id(other, db) == account_id
