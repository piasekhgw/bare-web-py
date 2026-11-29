from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import htpy as h
from fastapi.responses import HTMLResponse
from htpy import Node

from app.capabilities.database import Post
from app.capabilities.ui import button, card, layout

LINK_CLASSES = "text-sm font-medium underline decoration-zinc-400 underline-offset-4 hover:decoration-black"
TEXTAREA_CLASSES = (
    "w-full resize-y border border-zinc-400 bg-white px-3 py-2 text-sm "
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black"
)


@dataclass(frozen=True)
class Field:
    value: str = ""
    error: str = ""


def _private_page(title: str, content: Node, status_code: int = 200) -> HTMLResponse:
    page = layout(title=title)[h.div(hx_boost="false", hx_history="false", class_="space-y-6 py-6")[content]]
    return HTMLResponse(str(page), status_code=status_code, headers={"Cache-Control": "no-store"})


def _csrf_input(token: str) -> h.VoidElement:
    return h.input(type="hidden", name="_csrf", value=token)


def post_list(posts: Iterable[Post], token: str) -> HTMLResponse:
    entries = [
        h.article(class_="space-y-3 border border-zinc-300 p-4")[
            h.h2(class_="break-words text-lg font-semibold")[post.title],
            h.p(class_="whitespace-pre-wrap break-words text-zinc-700")[post.body],
            h.div(class_="flex flex-wrap items-center gap-4")[
                h.a(href=f"/posts/{post.id}/edit", class_=LINK_CLASSES)["Edit"],
                h.form(action=f"/posts/{post.id}/delete", method="post")[
                    _csrf_input(token), button(type="submit", variant="secondary")["Delete"]
                ],
            ],
        ]
        for post in posts
    ]
    return _private_page(
        "Posts",
        (
            h.header(class_="flex flex-wrap items-center justify-between gap-4")[
                h.h1(class_="text-2xl font-semibold")["Posts"],
                h.div(class_="flex flex-wrap items-center gap-4")[
                    h.a(href="/posts/new", class_=LINK_CLASSES)["Create a post"],
                    h.a(href="/profile", hx_boost="false", class_=LINK_CLASSES)["Profile"],
                    h.form(action="/logout", method="post")[
                        _csrf_input(token), button(type="submit", variant="secondary")["Sign out"]
                    ],
                ],
            ],
            h.div(class_="space-y-4")[entries or h.p(class_="text-zinc-600")["You have no posts yet."]],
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
            h.a(href="/posts", class_=LINK_CLASSES)["Back to posts"],
            h.h1(class_="text-2xl font-semibold")[heading],
            card(class_="sm:p-6")[
                h.form(action=action, method="post")[
                    _csrf_input(token),
                    h.div(class_="mb-4 flex flex-col gap-1")[
                        h.label(for_="title", class_="text-sm font-medium")["Title"],
                        h.textarea(
                            class_=TEXTAREA_CLASSES, name="title", id="title", rows=2, aria_describedby="title-error"
                        )[title.value],
                        h.div(class_="text-sm text-red-700 [&>p:empty]:hidden")[h.p(id="title-error")[title.error]],
                    ],
                    h.div(class_="mb-5 flex flex-col gap-1")[
                        h.label(for_="body", class_="text-sm font-medium")["Body"],
                        h.textarea(
                            class_=TEXTAREA_CLASSES, name="body", id="body", rows=8, aria_describedby="body-error"
                        )[body.value],
                        h.div(class_="text-sm text-red-700 [&>p:empty]:hidden")[h.p(id="body-error")[body.error]],
                    ],
                    button(type="submit")["Save post"],
                ],
            ],
        ),
        status_code,
    )
