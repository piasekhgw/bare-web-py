import htpy as h

from app.capabilities import ui


def home_page() -> h.Element:
    """Landing page that doubles as a showcase of the shared ui components."""
    return ui.layout(title="Home")[
        h.header(class_="flex items-center justify-between gap-4 border-b border-black pb-4")[
            h.h1(class_="text-xl font-bold")[ui.APP_NAME],
            ui.badge(variant="muted")["Home"],
        ],
        ui.card(title="Buttons")[
            h.div(class_="flex flex-wrap gap-2")[
                ui.button["Primary"],
                ui.button(variant="secondary")["Secondary"],
                ui.button(disabled=True)["Disabled"],
            ]
        ],
        ui.card(title="Badges")[
            h.div(class_="flex flex-wrap gap-2")[
                ui.badge["Default"],
                ui.badge(variant="solid")["Solid"],
                ui.badge(variant="muted")["Muted"],
            ]
        ],
        ui.card(title="Form")[
            h.form(action="/", method="get", class_="flex flex-col gap-4")[
                ui.input_field(name="q", label="Search", type="search", placeholder="Search"),
                h.div[ui.button(type="submit")["Submit"]],
            ]
        ],
        ui.card(title="Modal")[
            h.div[ui.button(variant="secondary", popovertarget="demo-modal")["Open modal"]],
            ui.modal(id="demo-modal", title="Native dialog")[
                h.p(class_="text-sm")["Opened with the Popover API. Press Esc or click outside to close."],
                h.div[ui.button(popovertarget="demo-modal", popovertargetaction="hide")["Got it"]],
            ],
        ],
    ]
