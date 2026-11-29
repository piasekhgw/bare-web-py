"""Capability `ui`: the shared look (wireframe style) of every page.

    from app.capabilities import ui
    ui.layout(title="Chat")[ui.button(variant="secondary", hx_post="/chat/messages")["Send"]]

Extra keyword arguments become attributes (hx_post -> hx-post); `class_` is
appended to the component's own classes.
"""

from app.capabilities.ui.components import badge, button, card, input_field, modal
from app.capabilities.ui.layout import APP_NAME, layout, not_found_page

__all__ = ["APP_NAME", "badge", "button", "card", "input_field", "layout", "modal", "not_found_page"]
