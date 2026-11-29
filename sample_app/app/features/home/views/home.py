import htpy as h

from app.capabilities import ui


def home_page() -> h.Element:
    return ui.layout(title="Home")[
        h.h1(class_="text-xl font-bold")[ui.APP_NAME],
        h.nav(aria_label="Home", class_="flex flex-wrap gap-4")[
            h.a(class_="underline", href="/register")["Register"],
            h.a(class_="underline", href="/login")["Sign in"],
            h.a(class_="underline", href="/posts")["View posts"],
        ],
    ]
