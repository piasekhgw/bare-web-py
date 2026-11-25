import pytest


@pytest.mark.spec("About page", "Greeting")
async def test_greeting(client):
    response = await client.get("/about")

    assert response.status_code == 200
    assert "Hello, visitor!" in response.text
