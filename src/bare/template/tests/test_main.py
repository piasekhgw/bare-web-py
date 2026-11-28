import re

from sqlalchemy import text

from app.main import app


async def test_pages_use_htmx_layout(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.text.startswith("<!doctype html>")
    assert 'hx-boost="true"' in response.text
    assert 'hx-swap="innerHTML transition:true"' in response.text
    assert 'href="/static/app.css"' in response.text


async def test_cdn_scripts_are_allowed_by_the_policy(client):
    response = await client.get("/")

    policy = response.headers["content-security-policy"]
    for src in re.findall(r'<script src="([^"]+)"', response.text):
        assert src.startswith("https://cdn.jsdelivr.net/")
    assert "script-src 'self' https://cdn.jsdelivr.net" in policy


async def test_security_headers(client):
    response = await client.get("/")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    policy = response.headers["content-security-policy"]
    assert "script-src 'self' https://cdn.jsdelivr.net" in policy
    assert "unsafe-inline" not in policy
    assert "frame-ancestors 'none'" in policy
    for name in ("permissions-policy", "cross-origin-opener-policy", "cross-origin-resource-policy"):
        assert name in response.headers
    assert response.headers["cross-origin-embedder-policy"] == "require-corp"


async def test_unknown_path_returns_not_found_page(client):
    response = await client.get("/does-not-exist")

    assert response.status_code == 404
    assert "404" in response.text
    assert 'hx-boost="true"' in response.text
    assert response.headers["x-frame-options"] == "DENY"


async def test_api_documentation_is_not_published(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(path)).status_code == 404


async def test_unhandled_database_failure_returns_a_generic_response(client, connection, monkeypatch, caplog):
    await connection.execute(text("CREATE TEMP TABLE confidential (value text CHECK (length(value) < 2))"))
    marker = "private-row-value"
    monkeypatch.setattr(app.router, "routes", app.router.routes.copy())

    @app.get("/test-database-failure")
    async def fail():
        await connection.execute(text("INSERT INTO confidential VALUES (:value)"), {"value": marker})

    response = await client.get("/test-database-failure")

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert "Database request failed (IntegrityError)" in caplog.text
    assert marker not in caplog.text
    assert "INSERT INTO" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
