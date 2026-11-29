import asyncio
import os
import re
import smtplib
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import OperationalError
from starlette.middleware.sessions import SessionMiddleware

from app.capabilities.auth_session import AccountIdDep
from app.capabilities.database import Account, AuthRateWindow, AuthSession, PasswordResetGrant, Session
from app.capabilities.mail import base_url
from app.features.accounts import routes
from app.features.accounts.routes import router
from app.features.accounts.services import fields, recovery

PASSWORD = "  an éxact password  "
NEW = "a replacement password"
ACK = "If the account exists, a password reset link will be sent."


@pytest.fixture
def account_app():
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="accounts-test")
    app.include_router(router)

    @app.get("/session-probe")
    async def current_account(account_id: AccountIdDep):
        return str(account_id)

    return app


def browser(app, *, source=("192.0.2.1", 123)):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=source), base_url="http://foreign.example")


async def submit(client, path, pairs, *, csrf_path=None):
    page = await client.get(csrf_path or path)
    token = re.findall(r'name="_csrf" value="([^"]+)"', page.text)[0]
    return await client.post(path, data=pairs, headers={"X-CSRF-Token": token})


async def register(client, email, password=PASSWORD):
    return await submit(client, "/register", {"email": email, "password": password})


async def login(client, email, password=PASSWORD):
    return await submit(client, "/login", {"email": email, "password": password})


async def request_link(client, email):
    return await submit(client, "/forgot-password", {"email": email})


def emailed_token(outbox):
    return re.findall(r"/reset-password\?token=([\w-]+)", outbox[-1].get_content())[0]


async def reset(client, token, password=NEW):
    return await submit(client, "/reset-password", {"token": token, "password": password}, csrf_path="/login")


def digest(value):
    return sha256(value.encode()).hexdigest()


def assert_redirect(response, location):
    assert (response.status_code, response.headers["location"]) == (303, location)


@pytest.mark.spec("Account pages and forms", "Forms are accessible from account pages")
@pytest.mark.parametrize("path", ["/register", "/login", "/forgot-password"])
async def test_forms(client, path):
    response = await client.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    for text in ("<title>", "<label>", 'name="_csrf"', 'hx-boost="false"', 'hx-history="false"'):
        assert text in response.text
    if path == "/login":
        assert all(f'href="{link}"' in response.text for link in ("/register", "/forgot-password"))


@pytest.mark.spec("Account pages and forms", "Account writes require CSRF")
@pytest.mark.parametrize("path", ["/register", "/login", "/forgot-password"])
@pytest.mark.parametrize("csrf", [{}, {"_csrf": "forged"}])
async def test_csrf(client, path, csrf, outbox):
    await client.get("/login")
    assert (
        await client.post(path, data={"email": "person@example.com", "password": PASSWORD, **csrf})
    ).status_code == 403
    async with Session() as db:
        for model in (Account, AuthSession, PasswordResetGrant, AuthRateWindow):
            assert await db.scalar(select(model)) is None
    assert outbox == []


@pytest.mark.spec("Account pages and forms", "Account writes require CSRF")
@pytest.mark.parametrize("path", ["/logout", "/reset-password"])
@pytest.mark.parametrize("csrf", [{}, {"_csrf": "forged"}])
async def test_csrf_preserves_session_and_reset_grant(account_app, path, csrf, outbox):
    email = "person@example.com"
    async with browser(account_app) as client:
        assert_redirect(await register(client, email), "/login")
        assert_redirect(await login(client, email), "/posts")
        await request_link(client, email)
        token = emailed_token(outbox)
        probe = await client.get("/session-probe")
        assert probe.status_code == 200
        session_payload = client.cookies["session"].split(".")[0]
        async with Session() as db:
            password_hash = (await db.scalars(select(Account.password_hash))).one()
            rate_counts = dict((await db.execute(select(AuthRateWindow.key_digest, AuthRateWindow.count))).all())

        data = {"token": token, "password": NEW} if path == "/reset-password" else {}
        response = await client.post(path, data={**data, **csrf})
        assert response.status_code == 403
        assert client.cookies["session"].split(".")[0] == session_payload
        after = await client.get("/session-probe")
        assert after.status_code == 200 and after.json() == probe.json()
        async with Session() as db:
            assert (await db.scalars(select(Account.password_hash))).one() == password_hash
            assert (
                dict((await db.execute(select(AuthRateWindow.key_digest, AuthRateWindow.count))).all()) == rate_counts
            )
        assert len(outbox) == 1
        assert_redirect(await reset(client, token), "/login")


@pytest.mark.spec("Validate account form fields", "Address validation and normalization")
@pytest.mark.parametrize("path", ["/register", "/login", "/forgot-password"])
@pytest.mark.parametrize(
    "values", ["", "a@localhost", "a..b@example.com", "K@example.com", "a@-ex.com", ["a@ex.com", "b@ex.com"]]
)
async def test_invalid_email(client, path, values):
    response = await submit(client, path, {"email": values, "password": PASSWORD})
    assert response.status_code == 422
    assert 'role="alert"' in response.text
    assert response.headers["content-type"].startswith("text/html")


@pytest.mark.spec("Validate account form fields", "Address validation and normalization")
@pytest.mark.spec("Register with an email and password", "Register and then sign in")
@pytest.mark.spec("Sign in", "A valid login opens the posts list")
async def test_registration_and_login(account_app):
    async with browser(account_app) as client:
        assert_redirect(await register(client, "  A.B+tag@EXAMPLE.COM  "), "/login")
        assert_redirect(await client.get("/session-probe"), "/login")
        async with Session() as db:
            account = (await db.scalars(select(Account))).one()
            assert account.email == "a.b+tag@example.com"
            assert account.password_hash.startswith("$argon2id$")
        assert_redirect(await login(client, " A.B+TAG@example.COM "), "/posts")
        assert (await client.get("/session-probe")).json() == str(account.id)


@pytest.mark.spec("Handle passwords safely", "Invalid credentials are not echoed")
@pytest.mark.parametrize("path", ["/register", "/reset-password"])
@pytest.mark.parametrize("password", ["sensitive", "A" * 129, None, ["sensitive", "duplicate"]])
async def test_invalid_password(client, outbox, path, password):
    data = {"email": "person@example.com"}
    before = None
    if path == "/reset-password":
        assert_redirect(await register(client, data["email"]), "/login")
        await request_link(client, data["email"])
        data["token"] = emailed_token(outbox)
        async with Session() as db:
            before = await db.scalar(select(Account.password_hash))
    if password is not None:
        data["password"] = password
    response = await submit(client, path, data, csrf_path="/login")
    assert response.status_code == 422
    assert 'role="alert"' in response.text
    assert "sensitive" not in response.text and "A" * 129 not in response.text
    async with Session() as db:
        assert await db.scalar(select(Account.password_hash)) == before


@pytest.mark.spec("Sign in", "Wrong passwords and unknown accounts have a common response")
async def test_generic_login(client, monkeypatch):
    assert_redirect(await register(client, "person@example.com"), "/login")
    seen = []
    verify = fields._PASSWORD_HASH.verify

    def record(password, password_hash):
        seen.append(password_hash)
        return verify(password, password_hash)

    monkeypatch.setattr(fields._PASSWORD_HASH, "verify", record)
    wrong = await login(client, "person@example.com", "incorrect")
    unknown = await login(client, "unknown@example.com", "incorrect")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.text == unknown.text
    assert len(seen) == 2 and seen[0] != seen[1]
    assert seen[0].split("$")[1:4] == seen[1].split("$")[1:4]
    async with Session() as db:
        assert await db.scalar(select(AuthSession)) is None


@pytest.mark.spec("Sign out", "The user can sign out")
@pytest.mark.parametrize("state", ["active", "expired", "revoked", "absent"])
async def test_logout(account_app, state):
    async with browser(account_app) as client:
        if state != "absent":
            await register(client, "person@example.com")
            await login(client, "person@example.com")
            assert (await client.get("/session-probe")).status_code == 200
        if state in ("expired", "revoked"):
            async with Session() as db:
                await db.execute(
                    update(AuthSession).values(expires_at=datetime.now(UTC))
                    if state == "expired"
                    else delete(AuthSession)
                )
                await db.commit()
        assert_redirect(await submit(client, "/logout", {}, csrf_path="/login"), "/login")
        assert_redirect(await client.get("/session-probe"), "/login")
        async with Session() as db:
            assert await db.scalar(select(AuthSession)) is None


@pytest.mark.spec("Request password recovery", "Recovery returns the same public acknowledgement")
@pytest.mark.spec("Issue and deliver password reset links", "A recovery link is issued for a known address")
async def test_recovery(account_app, outbox, monkeypatch, independent_requests):
    from app.capabilities.mail import send

    async def verify_grant(*, to, subject, body):
        token = re.findall(r"token=([\w-]+)", body)[0]
        assert body == f"Reset your password: {base_url()}/reset-password?token={token}\n"
        async with Session() as db:
            grant = (await db.scalars(select(PasswordResetGrant))).one()
            assert grant.token_digest == digest(token)
            assert timedelta(minutes=29) < grant.expires_at - datetime.now(UTC) <= timedelta(minutes=30)
            assert await db.scalar(select(Account.email).where(Account.id == grant.account_id)) == to
        await send(to=to, subject=subject, body=body)

    source, email = independent_requests
    monkeypatch.setattr(recovery, "send", verify_grant)
    async with browser(account_app, source=source) as client:
        unknown = await request_link(client, email)
        assert outbox == []
        await register(client, email)
        known = await request_link(client, f" {email.upper()} ")
        assert known.status_code == unknown.status_code == 200
        assert known.text == unknown.text and ACK in known.text
        assert len(outbox) == 1


@pytest.mark.spec("Issue and deliver password reset links", "An SMTP failure does not disclose an account")
async def test_failed_delivery(client, monkeypatch, caplog, outbox):
    from app.capabilities.mail import send

    async def fail(**kwargs):
        raise smtplib.SMTPException(f"SMTP credentials and recipient {kwargs['to']} {kwargs['body']}")

    await register(client, "person@example.com")
    monkeypatch.setattr(recovery, "send", fail)
    failure = await request_link(client, "person@example.com")
    assert outbox == []
    monkeypatch.setattr(recovery, "send", send)
    success = await request_link(client, "person@example.com")
    assert failure.status_code == success.status_code == 200
    assert failure.text == success.text and len(outbox) == 1
    assert "Password recovery failed (SMTPException)" in caplog.text
    assert all(secret not in caplog.text for secret in ("person@example.com", "credentials", "token="))


@pytest.mark.spec("Display reset form", "Reading a link preserves it")
@pytest.mark.spec("Reset an account password", "Reset changes the password and revokes old access")
@pytest.mark.spec(
    "Clear only the reset account's active browser session", "Reset clears an active cookie for the same account"
)
async def test_reset_revokes_only_target(account_app, outbox):
    async with browser(account_app) as target, browser(account_app) as old, browser(account_app) as other:
        await register(target, "person@example.com")
        await register(other, "other@example.com")
        for client, email in [
            (target, "person@example.com"),
            (old, "person@example.com"),
            (other, "other@example.com"),
        ]:
            assert_redirect(await login(client, email), "/posts")
        await request_link(target, "person@example.com")
        token = emailed_token(outbox)
        await request_link(target, "person@example.com")
        outstanding = emailed_token(outbox)
        await request_link(other, "other@example.com")
        other_token = emailed_token(outbox)
        for _ in range(2):
            page = await target.get("/reset-password", params={"token": token})
            assert page.status_code == 200
            assert page.headers["cache-control"] == "no-store"
            assert page.headers["referrer-policy"] == "no-referrer"
            assert f'value="{token}"' in page.text
            assert token not in re.findall(r"<title>(.*?)</title>", page.text)[0]

        assert_redirect(await reset(target, token), "/login")
        assert "session" not in target.cookies
        assert (await reset(target, token)).status_code == 400
        assert_redirect(await old.get("/session-probe"), "/login")
        assert (await other.get("/session-probe")).status_code == 200
        assert (await old.get("/reset-password", params={"token": outstanding})).status_code == 400
        assert (await other.get("/reset-password", params={"token": other_token})).status_code == 200
        assert (await login(old, "person@example.com")).status_code == 401
        assert_redirect(await login(old, "person@example.com", NEW), "/posts")


@pytest.mark.spec("Reset an account password", "Invalid or expired links cannot reset a password")
async def test_invalid_reset(client, outbox):
    await register(client, "person@example.com")
    await request_link(client, "person@example.com")
    token = emailed_token(outbox)
    assert (await client.get("/reset-password", params={"token": token})).status_code == 200
    async with Session() as db:
        await db.execute(update(PasswordResetGrant).values(expires_at=datetime.now(UTC)))
        await db.commit()
    generic = await client.get("/reset-password")
    assert generic.status_code == 400
    for invalid in ("", "malformed", token, token_urlsafe(32)):
        get_response = await client.get("/reset-password", params={"token": invalid})
        post_response = await reset(client, invalid)
        assert get_response.status_code == post_response.status_code == 400
        assert get_response.text == post_response.text == generic.text
    assert_redirect(await login(client, "person@example.com"), "/posts")


@pytest.mark.spec("Reset an account password", "Invalid or expired links cannot reset a password")
@pytest.mark.parametrize("repeat_token", [False, True], ids=["missing-token", "repeated-token"])
async def test_invalid_token_fields_preserve_eligible_grant(client, outbox, repeat_token):
    email = "person@example.com"
    assert_redirect(await register(client, email), "/login")
    await request_link(client, email)
    token = emailed_token(outbox)
    assert (await client.get("/reset-password", params={"token": token})).status_code == 200
    generic = await client.get("/reset-password")
    assert generic.status_code == 400
    data: dict[str, str | list[str]] = {"password": NEW}
    if repeat_token:
        repeated = await client.get("/reset-password", params={"token": [token, token]})
        assert (repeated.status_code, repeated.text) == (400, generic.text)
        data["token"] = [token, token]

    response = await submit(client, "/reset-password", data, csrf_path="/login")

    assert (response.status_code, response.text) == (400, generic.text)
    assert_redirect(await login(client, email), "/posts")
    assert_redirect(await reset(client, token), "/login")


@pytest.mark.spec(
    "Clear only the reset account's active browser session", "Reset preserves an active session for another account"
)
@pytest.mark.spec(
    "Clear only the reset account's active browser session", "Reset succeeds without an active browser session"
)
@pytest.mark.parametrize("state", ["other", "expired", "revoked", "malformed", "absent"])
async def test_reset_keeps_other_browser_state(account_app, outbox, state):
    async with browser(account_app) as client:
        await register(client, "person@example.com")
        if state != "absent":
            await register(client, "other@example.com")
            await login(client, "other@example.com")
        if state in ("expired", "revoked", "malformed"):
            async with Session() as db:
                await db.execute(
                    update(AuthSession).values(expires_at=datetime.now(UTC))
                    if state == "expired"
                    else delete(AuthSession)
                )
                await db.commit()
        if state == "malformed":
            import base64
            import json

            from itsdangerous import TimestampSigner

            state_data = base64.b64encode(json.dumps({"session_token": "malformed"}).encode())
            client.cookies.clear()
            client.cookies.set(
                "session", TimestampSigner("accounts-test").sign(state_data).decode(), domain="foreign.example"
            )
        await request_link(client, "person@example.com")
        cookies = dict(client.cookies)
        assert_redirect(await reset(client, emailed_token(outbox)), "/login")
        # Starlette may refresh a cookie's timestamp, but preserves its signed payload.
        assert client.cookies["session"].split(".")[0] == cookies["session"].split(".")[0]
        assert (await client.get("/session-probe")).status_code == (200 if state == "other" else 303)


@pytest.mark.spec(
    "Clear only the reset account's active browser session", "A failed reset commit leaves the browser session intact"
)
async def test_reset_commit_failure(client, outbox, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession

    await register(client, "person@example.com")
    await login(client, "person@example.com")
    await request_link(client, "person@example.com")
    token = emailed_token(outbox)
    original = AsyncSession.commit

    async def commit(db):
        if any(isinstance(model, Account) for model in db.identity_map.values()):
            raise OperationalError(None, None, RuntimeError("private diagnostic"))
        await original(db)

    monkeypatch.setattr(AsyncSession, "commit", commit)
    response = await reset(client, token)
    assert response.status_code == 500
    assert response.headers.get("set-cookie", "").find("Max-Age=0") == -1
    assert (await client.get("/reset-password", params={"token": token})).status_code == 200


@pytest.mark.spec("Throttle account abuse", "Default allowances apply")
@pytest.mark.parametrize(
    "path,allowance", [("/register", 10), ("/login", 50), ("/forgot-password", 20), ("/reset-password", 30)]
)
async def test_source_limits(client, path, allowance):
    page = await client.get("/login")
    csrf = re.findall(r'name="_csrf" value="([^"]+)"', page.text)[0]
    for _ in range(allowance):
        response = await client.post(path, data={"_csrf": csrf})
        assert response.status_code == (400 if path == "/reset-password" else 422)
    response = await client.post(path, data={"_csrf": csrf})
    assert response.status_code == 429
    assert 1 <= int(response.headers["retry-after"]) <= (900 if path in ("/login", "/reset-password") else 3600)


@pytest.mark.spec("Throttle account abuse", "Recovery throttling does not disclose membership")
@pytest.mark.spec("Throttle account abuse", "A subsequent window restores allowance")
@pytest.mark.spec("Rate limit keys and retention", "Rate limits use normalized addresses")
async def test_recovery_limits(account_app, outbox):
    async with browser(account_app, source=None) as client:
        await register(client, "person@example.com")
        for i in range(20):
            response = await request_link(client, " PERSON@example.COM " if i % 2 else "person@example.com")
            assert response.status_code == 200 and ACK in response.text
        assert len(outbox) == 3
        for email in ("person@example.com", "other@example.com"):
            assert (await request_link(client, email)).status_code == 429
        async with Session() as db:
            counters = dict((await db.execute(select(AuthRateWindow.key_digest, AuthRateWindow.count))).all())
            assert counters[digest("accounts:/forgot-password:source:")] == 20
            assert counters[digest("accounts:/forgot-password:address:person@example.com")] == 3
            await db.execute(
                update(AuthRateWindow).values(
                    expires_at=AuthRateWindow.window_start,
                    window_start=AuthRateWindow.window_start - timedelta(hours=1),
                )
            )
            await db.commit()
        assert (await request_link(client, "person@example.com")).status_code == 200
        assert len(outbox) == 4


@pytest.fixture
async def independent_requests(connection):
    """Use distinct database connections and remove the committed test records afterward."""
    namespace = uuid4().hex
    source = f"test-{namespace}"
    email = f"{namespace}@example.com"
    Session.configure(bind=connection.engine, join_transaction_mode="conditional_savepoint")
    try:
        yield (source, 123), email
    finally:
        async with Session() as db:
            await db.execute(delete(Account).where(Account.email == email))
            await db.execute(
                delete(AuthRateWindow).where(
                    AuthRateWindow.key_digest.in_(
                        [
                            digest(f"accounts:{path}:source:{source}")
                            for path in ("/register", "/login", "/forgot-password", "/reset-password")
                        ]
                        + [digest(f"accounts:{path}:address:{email}") for path in ("/login", "/forgot-password")]
                    )
                )
            )
            await db.commit()
        Session.configure(bind=connection, join_transaction_mode="create_savepoint")


@pytest.mark.spec("Register with an email and password", "Duplicate registration leaves the first account intact")
async def test_concurrent_registration(account_app, independent_requests):
    source, email = independent_requests
    async with browser(account_app, source=source) as first, browser(account_app, source=source) as second:
        results = await asyncio.gather(register(first, email), register(second, f" {email.upper()} ", NEW))
        for result in results:
            assert_redirect(result, "/login")
        statuses = [(await login(first, email)).status_code, (await login(second, email, NEW)).status_code]
        assert sorted(statuses) == [303, 401]
        async with Session() as db:
            assert len((await db.scalars(select(Account.id).where(Account.email == email))).all()) == 1


@pytest.mark.spec("Reset an account password", "Concurrent reset attempts allow one winner")
async def test_concurrent_resets(account_app, outbox, independent_requests, monkeypatch):
    source, email = independent_requests
    second_password = "a different replacement password"
    both_validated = asyncio.Barrier(2)
    replace_password = routes.replace_password

    async def replace_after_both_validate(request, session, digest, password):
        await both_validated.wait()
        return await replace_password(request, session, digest, password)

    async with browser(account_app, source=source) as first, browser(account_app, source=source) as second:
        assert_redirect(await register(first, email), "/login")
        await request_link(first, email)
        first_token = emailed_token(outbox)
        await request_link(first, email)
        second_token = emailed_token(outbox)
        assert first_token != second_token
        generic = await first.get("/reset-password")
        assert generic.status_code == 400

        monkeypatch.setattr(routes, "replace_password", replace_after_both_validate)
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            first_reset = tasks.create_task(reset(first, first_token, NEW))
            second_reset = tasks.create_task(reset(second, second_token, second_password))

        attempts = [(first_reset.result(), NEW), (second_reset.result(), second_password)]
        (accepted, winner), (rejected, loser) = sorted(attempts, key=lambda attempt: attempt[0].status_code)
        assert_redirect(accepted, "/login")
        assert (rejected.status_code, rejected.text) == (400, generic.text)
        assert_redirect(await login(first, email, winner), "/posts")
        assert (await login(second, email, loser)).status_code == 401
        assert (await login(second, email, PASSWORD)).status_code == 401


@pytest.mark.spec("Reset an account password", "Concurrent login cannot preserve an old password session")
async def test_concurrent_login_and_reset(account_app, outbox, independent_requests, monkeypatch):
    source, email = independent_requests
    async with browser(account_app, source=source) as signing_in, browser(account_app, source=source) as resetting:
        assert_redirect(await register(signing_in, email), "/login")
        await request_link(resetting, email)
        token = emailed_token(outbox)
        async with Session() as db:
            old_hash = (await db.scalars(select(Account.password_hash).where(Account.email == email))).one()

        login_verified = asyncio.Event()
        resume_login = asyncio.Event()
        reset_backend = asyncio.get_running_loop().create_future()
        verify = routes.verify_password
        replace = routes.replace_password

        async def pause_after_verification(password, password_hash):
            verified = await verify(password, password_hash)
            assert password == PASSWORD and password_hash == old_hash and verified
            login_verified.set()
            await resume_login.wait()
            return verified

        async def record_reset_backend(request, session, digest, password):
            reset_backend.set_result(await session.scalar(select(func.pg_backend_pid())))
            return await replace(request, session, digest, password)

        with monkeypatch.context() as patches:
            patches.setattr(routes, "verify_password", pause_after_verification)
            patches.setattr(routes, "replace_password", record_reset_backend)
            async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
                sign_in_task = tasks.create_task(login(signing_in, email))
                await login_verified.wait()
                reset_task = tasks.create_task(reset(resetting, token))
                pid = await reset_backend
                # Let the reset either reach the database lock or finish before
                # releasing login. Starting its task alone does not prove overlap.
                async with Session() as observer:
                    while not reset_task.done():
                        if await observer.scalar(select(func.pg_blocking_pids(pid))):
                            break
                        await asyncio.sleep(0.01)
                resume_login.set()

        sign_in, replacement = sign_in_task.result(), reset_task.result()
        assert sign_in.status_code in (303, 401)
        assert_redirect(replacement, "/login")
        assert_redirect(await signing_in.get("/session-probe"), "/login")
        assert_redirect(await login(signing_in, email, NEW), "/posts")


@pytest.mark.spec("Throttle account abuse", "Login allowance is shared")
async def test_concurrent_address_limits(account_app, independent_requests, monkeypatch):
    source, email = independent_requests
    attempts = []

    async def verify(password, password_hash):
        attempts.append((password, password_hash))
        return False

    monkeypatch.setattr(routes, "verify_password", verify)
    async with browser(account_app, source=source) as first, browser(account_app, source=source) as second:
        for _ in range(9):
            assert (await login(first, email)).status_code == 401
        results = await asyncio.gather(login(first, email), login(second, f" {email.upper()} "))
        assert sorted(result.status_code for result in results) == [401, 429]
        assert len(attempts) == 10
        limited = next(result for result in results if result.status_code == 429)
        assert 1 <= int(limited.headers["retry-after"]) <= 900


@pytest.mark.spec(
    "Keep password reset tokens out of diagnostics",
    "Development delivery preserves the link and diagnostics omit the token",
)
async def test_development_delivery(account_app, independent_requests):
    source, email = independent_requests
    async with browser(account_app, source=source) as client:
        assert_redirect(await register(client, email), "/login")

    script = r"""
import asyncio
import re
import sys
from contextlib import redirect_stdout
from io import StringIO

import httpx
from app.main import app

async def run():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=(sys.argv[1], 123))
        async with httpx.AsyncClient(transport=transport, base_url="http://foreign.example") as browser:
            page = await browser.get("/forgot-password")
            csrf = re.search(r'name="_csrf" value="([^"]+)"', page.text)[1]
            output = StringIO()
            with redirect_stdout(output):
                response = await browser.post("/forgot-password", data={"email": sys.argv[2], "_csrf": csrf})
            assert response.status_code == 200
            print(output.getvalue(), end="")
            token = re.search(r"/reset-password\?token=([\w-]+)", output.getvalue())[1]
            page = await browser.get("/reset-password", params={"token": token})
            assert page.status_code == 200
            assert token not in re.search(r"<title>(.*?)</title>", page.text)[1]

asyncio.run(run())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        source[0],
        email,
        env={**os.environ, "APP_ENV": "development"},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()
    token = re.findall(rb"/reset-password\?token=([\w-]+)", stdout)[0]
    assert stdout.count(token) == 1
    assert b"GET /reset-password?token=[FILTERED]" in stdout
    assert token not in stderr


@pytest.mark.spec("Reset an account password", "Invalid or expired links cannot reset a password")
async def test_link_expires_while_hashing(client, outbox, monkeypatch):
    await register(client, "person@example.com")
    await request_link(client, "person@example.com")
    token = emailed_token(outbox)
    clock = datetime.now(UTC)

    class ResetClock:
        @staticmethod
        def now(tz):
            return clock.astimezone(tz)

    original_hash = recovery.hash_password

    async def hash_after_expiry(password):
        nonlocal clock
        clock += timedelta(minutes=31)
        return await original_hash(password)

    monkeypatch.setattr(recovery, "datetime", ResetClock)
    monkeypatch.setattr(recovery, "hash_password", hash_after_expiry)
    assert (await reset(client, token)).status_code == 400
    assert_redirect(await login(client, "person@example.com"), "/posts")
