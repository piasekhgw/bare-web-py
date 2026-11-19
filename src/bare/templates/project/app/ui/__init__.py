"""Shared base components (wireframe style), a contract with every module:

    from app import ui
    ui.layout(title="Chat")[ui.button(variant="secondary", hx_post="/chat/messages")["Send"]]

Extra keyword arguments become attributes (hx_post -> hx-post); `class_` is
appended to the component's own classes. Every module's tests render each of
its views, so removing or renaming a component, argument or variant fails them.
"""

from app.ui.components import badge, button, card, input_field, modal
from app.ui.layout import layout, not_found_page

__all__ = ["badge", "button", "card", "input_field", "layout", "modal", "not_found_page"]
