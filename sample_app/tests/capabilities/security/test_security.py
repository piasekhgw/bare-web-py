import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from starlette.middleware.sessions import SessionMiddleware

from app.capabilities.security import csrf_token, require_csrf

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key="test-secret-" * 6)


@app.get("/token")
async def token(request: Request) -> str:
    return csrf_token(request)


@app.post("/protected", dependencies=[Depends(require_csrf)])
async def protected() -> str:
    return "ok"


@pytest.fixture
async def session_client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client


@pytest.mark.spec("CSRF token", "One token per session")
async def test_one_token_per_session(session_client):
    first = (await session_client.get("/token")).json()
    second = (await session_client.get("/token")).json()

    assert first == second
    assert len(first) >= 32


@pytest.mark.spec("CSRF token", "Sessions get different tokens")
async def test_sessions_get_different_tokens(session_client):
    first = (await session_client.get("/token")).json()
    session_client.cookies.clear()
    second = (await session_client.get("/token")).json()

    assert first != second


@pytest.mark.spec("CSRF verification", "A valid header")
async def test_valid_header(session_client):
    token = (await session_client.get("/token")).json()

    response = await session_client.post("/protected", headers={"X-CSRF-Token": token})

    assert response.status_code == 200


@pytest.mark.spec("CSRF verification", "A valid form field")
async def test_valid_form_field(session_client):
    token = (await session_client.get("/token")).json()

    response = await session_client.post("/protected", data={"_csrf": token})

    assert response.status_code == 200


@pytest.mark.spec("CSRF verification", "A missing or wrong token")
async def test_missing_or_wrong_token(session_client):
    await session_client.get("/token")

    assert (await session_client.post("/protected")).status_code == 403
    assert (await session_client.post("/protected", data={"_csrf": "wrong"})).status_code == 403
    assert (await session_client.post("/protected", headers={"X-CSRF-Token": "wrong"})).status_code == 403


@pytest.mark.spec("CSRF verification", "A session without a token")
async def test_session_without_token(session_client):
    response = await session_client.post("/protected", headers={"X-CSRF-Token": "anything"})

    assert response.status_code == 403


@pytest.mark.spec("CSRF verification", "Non-ASCII token")
async def test_non_ascii_form_token(session_client):
    await session_client.get("/token")

    response = await session_client.post("/protected", data={"_csrf": "ż"})

    assert response.status_code == 403


@pytest.mark.spec("CSRF verification", "Non-ASCII token")
async def test_non_ascii_header_overrides_valid_form_token(session_client):
    token = (await session_client.get("/token")).json()

    response = await session_client.post(
        "/protected", headers={b"X-CSRF-Token": b"\xe9"}, data={"_csrf": token}
    )

    assert response.status_code == 403
