from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import htpy as h
from fastapi.responses import HTMLResponse
from htpy import Node

from app.capabilities.database import Post
from app.capabilities.ui import layout


@dataclass(frozen=True)
class Field:
    value: str = ""
    error: str = ""


def _private_page(title: str, content: Node, status_code: int = 200) -> HTMLResponse:
    page = layout(title=title)[h.div(hx_boost="false", hx_history="false")[content]]
    return HTMLResponse(str(page), status_code=status_code, headers={"Cache-Control": "no-store"})


def _csrf_input(token: str) -> h.VoidElement:
    return h.input(type="hidden", name="_csrf", value=token)


def post_list(posts: Iterable[Post], token: str) -> HTMLResponse:
    entries = [
        h.article[
            h.h2[post.title],
            h.p(class_="whitespace-pre-wrap")[post.body],
            h.a(href=f"/posts/{post.id}/edit")["Edit"],
            h.form(action=f"/posts/{post.id}/delete", method="post")[
                _csrf_input(token), h.button(type="submit")["Delete"]
            ],
        ]
        for post in posts
    ]
    return _private_page(
        "Posts",
        (
            h.h1["Posts"],
            h.a(href="/posts/new")["Create a post"],
            h.form(action="/logout", method="post")[_csrf_input(token), h.button(type="submit")["Sign out"]],
            entries or h.p["You have no posts yet."],
        ),
    )


def post_form(
    token: str,
    title: Field = Field(),
    body: Field = Field(),
    *,
    post_id: UUID | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    heading, action = ("New post", "/posts") if post_id is None else ("Edit post", f"/posts/{post_id}/edit")
    return _private_page(
        heading,
        (
            h.h1[heading],
            h.form(action=action, method="post")[
                _csrf_input(token),
                h.label(for_="title")["Title"],
                h.textarea(name="title", id="title", rows=2, aria_describedby="title-error")[title.value],
                h.p(id="title-error")[title.error],
                h.label(for_="body")["Body"],
                h.textarea(name="body", id="body", aria_describedby="body-error")[body.value],
                h.p(id="body-error")[body.error],
                h.button(type="submit")["Save post"],
            ],
            h.a(href="/posts")["Back to posts"],
        ),
        status_code,
    )
