import htpy as h

from app.capabilities.ui import layout


def profile_page(email: str) -> h.Element:
    return layout(title="Profile")[
        h.section(hx_history="false")[
            h.h1["Profile"],
            h.dl[h.dt["Email"], h.dd[email]],
            h.a(href="/posts", hx_boost="false")["Back to posts"],
        ]
    ]
