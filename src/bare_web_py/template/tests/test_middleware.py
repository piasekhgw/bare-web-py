import logging

from app.main import app
from app.middleware import request_log_line


def scope(path: str, query: str = "") -> dict:
    return {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": query.encode(),
        "http_version": "1.1",
        "client": ("203.0.113.7", 51234),
    }


def test_masks_secret_query_values():
    line = request_log_line(scope("/reset-password", "key=abc123&next=/orders&access_token=t0k"), 200, 0.001)

    assert "abc123" not in line
    assert "t0k" not in line
    assert "?key=[FILTERED]&next=/orders&access_token=[FILTERED] HTTP/1.1" in line


def test_masks_secret_values_when_query_names_are_encoded():
    query = "%74oken=reset-value&next=%2Forders%3Fsort%3Dnew&access%5fTO%4bEN=who%26knows"
    line = request_log_line(scope("/reset-password", query), 200, 0.001)

    assert line == (
        '"GET /reset-password?%74oken=[FILTERED]&next=%2Forders%3Fsort%3Dnew'
        '&access%5fTO%4bEN=[FILTERED] HTTP/1.1" 200 0.0010'
    )


def test_keeps_other_query_values():
    line = request_log_line(scope("/orders", "checkout=success"), 200, 0.001)

    assert line == '"GET /orders?checkout=success HTTP/1.1" 200 0.0010'


def test_drops_the_client_address():
    line = request_log_line(scope("/"), 200, 0.001)

    assert "203.0.113.7" not in line


async def test_startup_turns_off_the_server_access_log():
    """Uvicorn's access log would print client addresses and unmasked queries."""
    access_log = logging.getLogger("uvicorn.access")
    access_log.disabled = False

    async with app.router.lifespan_context(app):
        assert access_log.disabled
