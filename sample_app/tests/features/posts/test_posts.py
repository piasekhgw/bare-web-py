import base64
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, Request
from itsdangerous import TimestampSigner
from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware

from app.capabilities.auth_session import start_session
from app.capabilities.database import Account, Post, Session, get_session
from app.features.posts.routes import router

COOKIE_SECRET = uuid4().hex
FORM_TYPE = "application/x-www-form-urlencoded"
PARSER_OVERSIZED_BODY = "x" * (1024 * 1024 + 1)
IGNORED_FIELDS = {f"extra{index}": "x" for index in range(1000)}


@pytest.fixture
async def setup_posts():
    async with Session() as outer:
        bound = await outer.connection()
        application = FastAPI()
        application.add_middleware(SessionMiddleware, secret_key=COOKIE_SECRET)
        application.include_router(router)

        async def request_session():
            async with AsyncSession(bind=bound, join_transaction_mode="create_savepoint") as session:
                yield session

        application.dependency_overrides[get_session] = request_session
        async with (
            AsyncSession(bind=bound, join_transaction_mode="create_savepoint") as db,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as browser,
        ):
            yield browser, db, bound
        await outer.rollback()


async def add_account(db):
    account_id = uuid4()
    db.add(Account(id=account_id, email=f"{account_id}@example.com", password_hash="test"))
    await db.commit()
    return account_id


async def sign_in(browser, db, account_id):
    await db.scalar(select(Account.id).where(Account.id == account_id).with_for_update())
    request = Request({"type": "http", "session": {}})
    await start_session(request, db, account_id)
    cookie = TimestampSigner(COOKIE_SECRET).sign(base64.b64encode(json.dumps(request.session).encode()))
    browser.cookies.set("session", cookie.decode())


async def add_post(db, owner, **fields):
    post = Post(author_id=owner, **({"title": "Stored title", "body": "Stored body"} | fields))
    db.add(post)
    await db.flush()
    post_id = post.id
    await db.commit()
    return post_id


async def stored_posts(db):
    rows = await db.execute(select(Post.id, Post.author_id, Post.title, Post.body, Post.created_at))
    snapshot = set(rows.all())
    await db.rollback()
    return snapshot


async def token(browser):
    response = await browser.get("/posts/new")
    assert response.status_code == 200
    match = re.search(r'name="_csrf" value="([^"]+)"', response.text)
    assert match
    return match[1]


async def submit(browser, path, fields):
    return await browser.post(path, content=urlencode(fields, doseq=True), headers={"Content-Type": FORM_TYPE})


def assert_redirect(response, path="/posts"):
    assert response.status_code == 303
    assert response.headers["location"] == path


def assert_private(response, status=200):
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith("text/html")
    assert 'href="/static/app.css"' in response.text
    assert 'hx-boost="false"' in response.text
    assert 'hx-history="false"' in response.text


@pytest.mark.spec("Post pages are private", "Signed-out visitors cannot use posts")
async def test_signed_out(setup_posts):
    browser, _, connection = setup_posts

    def reject_post_queries(_conn, _cursor, statement, _parameters, _context, _executemany):
        assert not re.search(r"\bposts\b", statement, re.IGNORECASE)

    event.listen(connection.sync_connection, "before_cursor_execute", reject_post_queries)
    try:
        for method, path in [
            ("GET", "/posts"),
            ("GET", "/posts/new"),
            ("GET", "/posts/bad/edit"),
            ("POST", "/posts"),
            ("POST", "/posts/bad/edit"),
            ("POST", "/posts/bad/delete"),
        ]:
            response = await browser.request(method, path, content=b"{}", headers={"Content-Type": "application/json"})
            assert_redirect(response, "/login")
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", reject_post_queries)


@pytest.fixture
async def owned_post(setup_posts):
    browser, db, connection = setup_posts
    owner = await add_account(db)
    post_id = await add_post(db, owner)
    await sign_in(browser, db, owner)
    return browser, db, connection, owner, post_id, await token(browser)


@pytest.mark.spec("Post submission media type and CSRF", "Unsupported submission formats leave posts unchanged")
async def test_unsupported_formats(owned_post):
    browser, db, _, _, post_id, csrf = owned_post
    before = await stored_posts(db)
    for path in ("/posts", f"/posts/{post_id}/edit", f"/posts/{post_id}/delete"):
        for headers in ({}, {"X-CSRF-Token": csrf}):
            multipart = await browser.post(path, files={"title": (None, "Changed")}, headers=headers)
            json_response = await browser.post(path, json={"title": "Changed", "_csrf": csrf}, headers=headers)
            untyped = await browser.post(path, content=b"title=Changed", headers=headers)
            assert multipart.status_code == json_response.status_code == untyped.status_code == 415
    assert await stored_posts(db) == before


@pytest.mark.spec("Post submission media type and CSRF", "Post writes require CSRF")
async def test_csrf(owned_post):
    browser, db, _, _, post_id, _ = owned_post
    before = await stored_posts(db)
    for path in ("/posts", f"/posts/{post_id}/edit", f"/posts/{post_id}/delete", "/posts/bad/edit"):
        for csrf_fields in ({}, {"_csrf": "invalid"}):
            response = await submit(browser, path, {"title": "Changed", "body": "Changed"} | csrf_fields)
            assert response.status_code == 403
    assert await stored_posts(db) == before


@pytest.mark.spec("Post submission media type and CSRF", "Post writes require CSRF")
async def test_missing_csrf_with_oversized_body(owned_post):
    browser, db, _, _, _, _ = owned_post
    before = await stored_posts(db)
    response = await submit(browser, "/posts", {"title": "Valid", "body": PARSER_OVERSIZED_BODY})
    assert response.status_code == 403
    assert await stored_posts(db) == before


@pytest.mark.spec("Post lookup and ownership", "A guessed ID gives no access to another owner's post")
@pytest.mark.spec("Post lookup and ownership", "Post lookup takes precedence over field validation")
async def test_inaccessible_ids(owned_post):
    browser, db, _, _, _, csrf = owned_post
    other = await add_account(db)
    foreign_id = await add_post(db, other, title="Private foreign title", body="Private foreign body")
    before = await stored_posts(db)
    for action in ("edit", "delete"):
        for fields in ({"_csrf": csrf}, {"_csrf": csrf, "title": "\x00", "body": " "}):
            absent = await submit(browser, f"/posts/{uuid4()}/{action}", fields)
            assert absent.status_code == 404
            for post_id in (foreign_id, "malformed"):
                denied = await submit(browser, f"/posts/{post_id}/{action}", fields)
                assert denied.status_code == 404
                assert denied.content == absent.content
    absent = await browser.get(f"/posts/{uuid4()}/edit")
    assert absent.status_code == 404
    for post_id in (foreign_id, "malformed"):
        denied = await browser.get(f"/posts/{post_id}/edit")
        assert denied.status_code == 404
        assert denied.content == absent.content
        assert "Private foreign" not in denied.text
    assert await stored_posts(db) == before


@pytest.mark.spec("Post lookup and ownership", "Post lookup takes precedence over field validation")
async def test_inaccessible_ids_with_oversized_body(owned_post):
    browser, db, _, _, _, csrf = owned_post
    other = await add_account(db)
    foreign_id = await add_post(db, other)
    before = await stored_posts(db)
    fields = {"_csrf": csrf, "title": "Valid", "body": PARSER_OVERSIZED_BODY}
    for action in ("edit", "delete"):
        absent_id = uuid4()
        absent = await submit(browser, f"/posts/{absent_id}/{action}", {"_csrf": csrf})
        assert absent.status_code == 404
        for post_id in ("malformed", absent_id, foreign_id):
            denied = await submit(browser, f"/posts/{post_id}/{action}", fields)
            assert denied.status_code == 404
            assert denied.content == absent.content
    assert await stored_posts(db) == before


@pytest.mark.spec("Private HTML responses", "Post forms and list are private HTML")
async def test_private_html(owned_post):
    browser, _, _, _, post_id, csrf = owned_post
    for path in ("/posts", "/posts/new", f"/posts/{post_id}/edit"):
        assert_private(await browser.get(path))
    payload = '<script>alert("x")</script>'
    for path in ("/posts", f"/posts/{post_id}/edit"):
        invalid = await submit(browser, path, {"_csrf": csrf, "body": payload})
        assert_private(invalid, 422)
        assert payload not in invalid.text
        assert "&lt;script&gt;" in invalid.text
        assert '<p id="title-error">Submit exactly one title.</p>' in invalid.text


@pytest.mark.spec("List own posts", "The list contains only the owner's posts")
async def test_ordered_list(setup_posts):
    browser, db, _ = setup_posts
    owner = await add_account(db)
    foreign = await add_account(db)
    created = datetime.now(UTC)
    low, high = sorted((uuid4(), uuid4()))
    await add_post(db, owner, id=low, title="Lower tie", body="Lower body", created_at=created)
    await add_post(db, owner, id=high, title="<b>Higher tie</b>", body="<i>Higher body</i>", created_at=created)
    await add_post(db, owner, title="Oldest", body="Old body", created_at=created - timedelta(days=1))
    await add_post(db, foreign, title="Hidden title", body="Hidden body")
    await sign_in(browser, db, owner)
    csrf = await token(browser)

    page = await browser.get("/posts")
    assert_private(page)
    assert page.text.index("&lt;b&gt;Higher tie&lt;/b&gt;") < page.text.index("Lower tie") < page.text.index("Oldest")
    for body in ("&lt;i&gt;Higher body&lt;/i&gt;", "Lower body", "Old body"):
        assert body in page.text
    for raw in ("<b>Higher tie</b>", "<i>Higher body</i>", "Hidden title", "Hidden body"):
        assert raw not in page.text
    assert f'href="/posts/{high}/edit"' in page.text
    for action in ("/logout", f"/posts/{high}/delete"):
        assert f'<form action="{action}" method="post"><input type="hidden" name="_csrf" value="{csrf}">' in page.text


@pytest.mark.spec("List own posts", "An empty list offers creation")
async def test_empty_list(setup_posts):
    browser, db, _ = setup_posts
    await sign_in(browser, db, await add_account(db))
    page = await browser.get("/posts")
    assert_private(page)
    assert "You have no posts yet." in page.text
    assert 'href="/posts/new"' in page.text


@pytest.mark.spec("List own posts", "The posts list offers profile navigation")
@pytest.mark.parametrize("has_posts", [False, True], ids=["empty", "populated"])
async def test_profile_navigation(setup_posts, has_posts):
    browser, db, _ = setup_posts
    owner = await add_account(db)
    if has_posts:
        await add_post(db, owner)
    await sign_in(browser, db, owner)
    csrf = await token(browser)

    page = await browser.get("/posts")
    assert_private(page)
    assert re.search(r'<a\b(?=[^>]*\bhref="/profile")(?=[^>]*\bhx-boost="false")[^>]*>Profile</a>', page.text)
    assert 'href="/posts/new"' in page.text
    assert f'<form action="/logout" method="post"><input type="hidden" name="_csrf" value="{csrf}">' in page.text
    assert "Sign out</button>" in page.text


@pytest.mark.spec("Create and edit a post", "An owner creates and edits a post")
@pytest.mark.spec("Validate post submissions", "A submitted owner field cannot transfer ownership")
async def test_create_and_edit(setup_posts):
    browser, db, _ = setup_posts
    owner = await add_account(db)
    other = await add_account(db)
    await sign_in(browser, db, owner)
    blank = await browser.get("/posts/new")
    assert_private(blank)
    assert 'name="title" id="title" rows="2" aria-describedby="title-error"></textarea>' in blank.text
    assert 'aria-describedby="body-error"></textarea>' in blank.text

    ignored = {"_csrf": await token(browser), "author_id": str(other), "owner_id": str(other), "id": str(uuid4())}
    assert_redirect(await submit(browser, "/posts", ignored | {"title": " <em>Title</em> ", "body": " Body\r\n "}))
    ((post_id, stored_owner, title, body, created),) = await stored_posts(db)
    assert isinstance(post_id, UUID)
    assert str(post_id) != ignored["id"]
    assert (stored_owner, title, body) == (owner, "<em>Title</em>", "Body")

    form = await browser.get(f"/posts/{post_id}/edit")
    assert_private(form)
    assert ">&lt;em&gt;Title&lt;/em&gt;</textarea>" in form.text
    assert ">Body</textarea>" in form.text
    new_title, new_body = "é" * 200, "🙂" * 10_000
    assert_redirect(await submit(browser, f"/posts/{post_id}/edit", ignored | {"title": new_title, "body": new_body}))
    assert await stored_posts(db) == {(post_id, owner, new_title, new_body, created)}


@pytest.mark.spec("Validate post submissions", "Invalid post content is rejected")
@pytest.mark.parametrize("field,limit", [("title", 200), ("body", 10_000)])
async def test_invalid_fields(owned_post, field, limit):
    browser, db, _, _, post_id, csrf = owned_post
    before = await stored_posts(db)
    for path in ("/posts", f"/posts/{post_id}/edit"):
        for value in ([], ["one", "two"], " \t\r\n ", "x" * (limit + 1), "lead\x00end"):
            response = await submit(browser, path, {"_csrf": csrf, "title": "New", "body": "New"} | {field: value})
            assert_private(response, 422)
            assert re.search(rf'<p id="{field}-error">[^<]+</p>', response.text)
    assert await stored_posts(db) == before


@pytest.mark.spec("Validate post submissions", "Invalid post content is rejected")
async def test_body_above_parser_limit_has_field_error(owned_post):
    browser, db, _, _, post_id, csrf = owned_post
    before = await stored_posts(db)
    fields = {"_csrf": csrf, "title": "Valid", "body": PARSER_OVERSIZED_BODY}
    for path in ("/posts", f"/posts/{post_id}/edit"):
        response = await submit(browser, path, fields)
        assert_private(response, 422)
        assert re.search(r'<p id="body-error">[^<]+</p>', response.text)
        response = await browser.post(
            path,
            content=urlencode({"title": "Valid", "body": PARSER_OVERSIZED_BODY}),
            headers={"Content-Type": FORM_TYPE, "X-CSRF-Token": csrf},
        )
        assert_private(response, 422)
        assert re.search(r'<p id="body-error">[^<]+</p>', response.text)
    assert await stored_posts(db) == before


@pytest.mark.spec("Validate post submissions", "Editing enforces the submitted title length")
async def test_edit_checks_raw_line_endings(owned_post):
    browser, db, _, owner, _, csrf = owned_post
    title = "a" * 100 + "\n" + "b" * 99
    post_id = await add_post(db, owner, title=title)
    form = await browser.get(f"/posts/{post_id}/edit")
    assert f">{title}</textarea>" in form.text
    before = await stored_posts(db)
    response = await submit(
        browser, f"/posts/{post_id}/edit", {"_csrf": csrf, "title": title.replace("\n", "\r\n"), "body": "New body"}
    )
    assert_private(response, 422)
    assert re.search(r'<p id="title-error">[^<]+</p>', response.text)
    assert await stored_posts(db) == before


@pytest.mark.spec("Create and edit a post", "A concurrent deletion wins before edit")
async def test_disappearance_before_update(owned_post):
    browser, db, connection, _, post_id, csrf = owned_post

    def remove_before_update(conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.startswith("UPDATE posts "):
            conn.execute(delete(Post).where(Post.id == post_id))

    event.listen(connection.sync_connection, "before_cursor_execute", remove_before_update)
    try:
        response = await submit(browser, f"/posts/{post_id}/edit", {"_csrf": csrf, "title": "New", "body": "New"})
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", remove_before_update)
    assert response.status_code == 404
    assert {row.title for row in await stored_posts(db)} == {"Stored title"}


@pytest.mark.spec("Delete a post", "An owner deletes a post")
async def test_delete(owned_post):
    browser, db, _, _, post_id, csrf = owned_post
    path = f"/posts/{post_id}/delete"
    assert_redirect(await submit(browser, path, {"_csrf": csrf}))
    assert await stored_posts(db) == set()
    assert "Stored title" not in (await browser.get("/posts")).text
    assert (await submit(browser, path, {"_csrf": csrf})).status_code == 404


@pytest.mark.spec("Post lookup and ownership", "Post lookup takes precedence over field validation")
async def test_lookup_precedes_missing_body_with_many_fields(owned_post):
    browser, db, _, _, _, csrf = owned_post
    before = await stored_posts(db)
    fields = {"_csrf": csrf, "title": "valid"}
    for action in ("edit", "delete"):
        path = f"/posts/malformed/{action}"
        short = await submit(browser, path, fields)
        long = await submit(browser, path, fields | IGNORED_FIELDS)
        assert long.status_code == short.status_code == 404
        assert long.content == short.content
    assert await stored_posts(db) == before


@pytest.mark.spec("Post submission media type and CSRF", "Post writes require CSRF")
async def test_missing_csrf_with_many_fields(owned_post):
    browser, db, _, _, _, _ = owned_post
    before = await stored_posts(db)
    response = await submit(browser, "/posts", {"title": "valid", "body": "valid"} | IGNORED_FIELDS)
    assert response.status_code == 403
    assert await stored_posts(db) == before


@pytest.mark.spec("Validate post submissions", "Invalid post content is rejected")
async def test_repeated_title_with_many_fields(owned_post):
    browser, db, _, _, _, csrf = owned_post
    before = await stored_posts(db)
    response = await browser.post(
        "/posts",
        content=urlencode({"title": ["a", "b"], "body": "valid"} | IGNORED_FIELDS, doseq=True),
        headers={"Content-Type": FORM_TYPE, "X-CSRF-Token": csrf},
    )
    assert_private(response, 422)
    assert '<p id="title-error">Submit exactly one title.</p>' in response.text
    assert await stored_posts(db) == before


@pytest.mark.spec("Post lookup and ownership", "A guessed ID gives no access to another owner's post")
async def test_foreign_post_with_many_fields(owned_post):
    browser, db, _, _, _, csrf = owned_post
    other = await add_account(db)
    foreign_id = await add_post(db, other, title="Private foreign title", body="Private foreign body")
    before = await stored_posts(db)
    for action in ("edit", "delete"):
        missing = await submit(browser, f"/posts/{uuid4()}/{action}", {"_csrf": csrf})
        malformed = await submit(browser, f"/posts/malformed/{action}", {"_csrf": csrf})
        foreign = await submit(
            browser, f"/posts/{foreign_id}/{action}", {"_csrf": csrf, "title": "valid"} | IGNORED_FIELDS
        )
        assert foreign.status_code == missing.status_code == malformed.status_code == 404
        assert foreign.content == missing.content == malformed.content
        assert "Private foreign" not in foreign.text
    assert await stored_posts(db) == before
