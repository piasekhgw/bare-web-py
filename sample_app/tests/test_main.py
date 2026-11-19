import re


async def test_root_renders_layout_with_htmx(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.text.startswith("<!doctype html>")
    assert 'hx-boost="true"' in response.text
    assert 'hx-swap="innerHTML transition:true"' in response.text
    assert 'href="/static/app.css"' in response.text
    assert "<dialog" in response.text


async def test_cdn_scripts_are_pinned_with_sri(client):
    response = await client.get("/")

    scripts = re.findall(r"<script[^>]*>", response.text)
    assert len(scripts) == 2
    for tag in scripts:
        assert re.search(r'src="https://cdn\.jsdelivr\.net/npm/[a-z.-]+@\d+\.\d+\.\d+/', tag)
        assert re.search(r'integrity="sha384-[A-Za-z0-9+/]{64}"', tag)
        assert 'crossorigin="anonymous"' in tag


async def test_security_headers(client):
    response = await client.get("/")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


async def test_unknown_path_returns_not_found_page(client):
    response = await client.get("/does-not-exist")

    assert response.status_code == 404
    assert "404" in response.text
    assert 'hx-boost="true"' in response.text
    assert response.headers["x-frame-options"] == "DENY"


async def test_api_documentation_is_not_published(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(path)).status_code == 404
