import httpx
import pytest
from fastapi import FastAPI

from app.capabilities import ui
from app.features.home.routes import router


@pytest.mark.spec("Home navigation", "Home provides entry points")
async def test_home_provides_entry_points() -> None:
    app = FastAPI()
    app.include_router(router)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert f"<title>Home · {ui.APP_NAME}</title>" in response.text
    assert f">{ui.APP_NAME}</h1>" in response.text
    assert 'href="/static/app.css"' in response.text
    assert 'href="/register">Register</a>' in response.text
    assert 'href="/login">Sign in</a>' in response.text
    assert 'href="/posts">View posts</a>' in response.text
