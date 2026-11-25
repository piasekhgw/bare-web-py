import re
from typing import Any

import htpy as h
from htpy import Node, with_children

BUTTON_BASE = (
    "inline-flex cursor-pointer items-center justify-center gap-2 border border-black px-4 py-2 "
    "text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 "
    "focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50"
)
BUTTON_VARIANTS = {
    "primary": "bg-black text-white hover:bg-zinc-800",
    "secondary": "bg-white text-black hover:bg-zinc-100",
}

BADGE_VARIANTS = {
    "default": "border-black bg-white text-black",
    "solid": "border-black bg-black text-white",
    "muted": "border-zinc-300 bg-white text-zinc-600",
}

INPUT_CLASSES = (
    "border border-black bg-white px-3 py-2 text-sm placeholder:text-zinc-400 "
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black"
)


@with_children
def button(
    children: Node, *, variant: str = "primary", type: str = "button", class_: str = "", **attrs: Any
) -> h.Element:
    """Wireframe button. Extra attributes (hx_post, popovertarget, disabled, ...)
    are passed through.

    ui.button(variant="secondary", hx_post="/chat/messages")["Send"]
    """
    return h.button(type=type, class_=f"{BUTTON_BASE} {BUTTON_VARIANTS[variant]} {class_}".strip(), **attrs)[children]


@with_children
def badge(children: Node, *, variant: str = "default", class_: str = "", **attrs: Any) -> h.Element:
    """Small inline label, e.g. for a status.

    ui.badge(variant="solid")["NEW"]
    """
    classes = f"inline-flex items-center border px-2 py-0.5 text-xs font-medium uppercase {BADGE_VARIANTS[variant]}"
    return h.span(class_=f"{classes} {class_}".strip(), **attrs)[children]


@with_children
def card(children: Node, *, title: str | None = None, class_: str = "", **attrs: Any) -> h.Element:
    """Bordered wireframe container with an optional heading.

    ui.card(title="Title")[h.p["Body"]]
    """
    return h.section(class_=f"flex flex-col gap-4 border border-black bg-white p-4 {class_}".strip(), **attrs)[
        title and h.h2(class_="text-base font-semibold")[title],
        children,
    ]


def input_field(
    *, name: str, label: str, type: str = "text", id: str | None = None, class_: str = "", **attrs: Any
) -> h.Element:
    """Labelled wireframe text input. Extra attributes go to the <input>.

    ui.input_field(name="email", label="Email", type="email", required=True)
    """
    id = id or "input-" + re.sub(r"[^A-Za-z0-9_-]", "-", name)
    return h.div(class_="flex flex-col gap-1")[
        h.label(for_=id, class_="text-sm font-medium")[label],
        h.input(id=id, name=name, type=type, class_=f"{INPUT_CLASSES} {class_}".strip(), **attrs),
    ]


@with_children
def modal(children: Node, *, id: str, title: str) -> h.Element:
    """Native <dialog> driven by the Popover API (no JavaScript).
    Open it with any button pointing at its id:

    ui.button(popovertarget="confirm")["Open"]
    ui.modal(id="confirm", title="Are you sure?")[h.p["..."]]
    """
    return h.dialog(
        id=id,
        popover=True,
        aria_labelledby=f"{id}-title",
        # `open:block` (matches :popover-open) keeps the dialog visible while it lacks [open].
        class_="m-auto w-full max-w-md border border-black bg-white p-0 text-black open:block backdrop:bg-black/50",
    )[
        h.div(class_="flex items-center justify-between gap-4 border-b border-black p-4")[
            h.h2(id=f"{id}-title", class_="text-base font-semibold")[title],
            h.button(
                type="button",
                popovertarget=id,
                popovertargetaction="hide",
                aria_label="Close",
                class_="cursor-pointer border border-black px-2 text-sm hover:bg-zinc-100",
            )["×"],
        ],
        h.div(class_="flex flex-col gap-4 p-4")[children],
    ]
