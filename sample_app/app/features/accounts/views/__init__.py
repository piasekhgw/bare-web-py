import htpy as h
from fastapi import Request
from fastapi.responses import HTMLResponse
from htpy import Node

from app.capabilities.security import csrf_token
from app.capabilities.ui import button, layout

TITLES = {
    "/register": "Register",
    "/login": "Sign in",
    "/forgot-password": "Recover your password",
    "/reset-password": "Reset your password",
}
NO_STORE = {"Cache-Control": "no-store"}
RESET_HEADERS = {**NO_STORE, "Referrer-Policy": "no-referrer"}


def page(path: str, content: Node, *, status: int = 200) -> HTMLResponse:
    title = TITLES[path]
    document = layout(title=title)[
        h.section(hx_boost="false", hx_history="false", class_="space-y-4")[
            h.h1(class_="text-2xl font-semibold")[title],
            content,
            h.nav(aria_label="Account pages", class_="flex flex-wrap gap-4")[
                [
                    h.a(href=href, class_="underline")[label]
                    for href, label in TITLES.items()
                    if href not in (path, "/reset-password")
                ]
            ],
        ]
    ]
    return HTMLResponse(
        str(document), status_code=status, headers=RESET_HEADERS if path == "/reset-password" else NO_STORE
    )


def form(
    request: Request, path: str, *, token: str | None = None, error: str | None = None, status: int = 200
) -> HTMLResponse:
    return page(
        path,
        h.form(method="post", action=path, aria_label=TITLES[path], class_="flex flex-col items-start gap-3")[
            h.p(role="alert")[error] if error else None,
            h.input(type="hidden", name="_csrf", value=csrf_token(request)),
            h.label[
                "Email address",
                h.input(type="email", name="email", autocomplete="email", required=True, class_="block border p-2"),
            ]
            if token is None
            else h.input(type="hidden", name="token", value=token),
            h.label[
                "Password",
                h.input(
                    type="password",
                    name="password",
                    autocomplete="current-password" if path == "/login" else "new-password",
                    required=True,
                    class_="block border p-2",
                ),
            ]
            if path != "/forgot-password"
            else None,
            button(type="submit")[TITLES[path]],
        ],
        status=status,
    )


def invalid_link() -> HTMLResponse:
    return page("/reset-password", h.p["This password reset link is invalid or has expired."], status=400)
