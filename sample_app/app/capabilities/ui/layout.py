import htpy as h
from htpy import Node, with_children

from app.capabilities.ui.components import card

# `bare-web-py init` rewrites APP_NAME, shown in page titles.
APP_NAME = "sample_app"

# htmx is loaded from a CDN pinned to exact versions with Subresource
# Integrity. When bumping a version, recompute its hash:
#   curl -sL <url> | openssl dgst -sha384 -binary | openssl base64 -A
HTMX_URL = "https://cdn.jsdelivr.net/npm/htmx.org@2.0.11/dist/htmx.min.js"
HTMX_INTEGRITY = "sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg"
HTMX_SSE_URL = "https://cdn.jsdelivr.net/npm/htmx-ext-sse@2.2.4/dist/sse.min.js"
HTMX_SSE_INTEGRITY = "sha384-A986SAtodyH8eg8x8irJnYUk7i9inVQqYigD6qZ9evobksGNIXfeFvDwLSHcp31N"


@with_children
def layout(children: Node, *, title: str) -> h.Element:
    """Main HTML5 document shell shared by every page.

    ui.layout(title="Chat")[h.h1["Hello"]]
    """
    return h.html(lang="en")[
        h.head[
            h.meta(charset="utf-8"),
            h.meta(name="viewport", content="width=device-width, initial-scale=1"),
            h.title[f"{title} · {APP_NAME}"],
            # htmx would inject an inline <style> for its indicators, which the CSP forbids.
            h.meta(name="htmx-config", content='{"includeIndicatorStyles": false}'),
            h.link(rel="stylesheet", href="/static/app.css"),
            # PWA adds <link rel="manifest" href="/manifest.json">.
            h.script(src=HTMX_URL, integrity=HTMX_INTEGRITY, crossorigin="anonymous", defer=True),
            h.script(src=HTMX_SSE_URL, integrity=HTMX_SSE_INTEGRITY, crossorigin="anonymous", defer=True),
        ],
        h.body(class_="min-h-screen bg-white text-black antialiased", hx_ext="sse")[
            h.main(
                class_="mx-auto flex max-w-3xl flex-col gap-4 p-4",
                hx_boost="true",
                hx_swap="innerHTML transition:true",
            )[children]
        ],
    ]


def not_found_page() -> h.Element:
    """Answers every 404 (exception handler in main.py)."""
    return layout(title="Not found")[
        card(title="404 — Not found")[
            h.p(class_="text-sm")["The page you are looking for does not exist."],
            h.div[h.a(href="/", class_="text-sm underline hover:bg-zinc-100")["Back home"]],
        ]
    ]
