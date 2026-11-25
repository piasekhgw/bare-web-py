import pytest

from app.capabilities import ui


@pytest.mark.spec("Home page", "Showcase")
async def test_showcase(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert f"<title>Home · {ui.APP_NAME}</title>" in response.text
    assert f">{ui.APP_NAME}</h1>" in response.text
    assert "<button" in response.text
    assert ">Solid</span>" in response.text
    assert 'type="search"' in response.text
    assert '<dialog id="demo-modal" popover' in response.text
