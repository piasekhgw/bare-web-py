import re

import htpy as h
import pytest

from app.capabilities import ui

PINNED_SCRIPT = re.compile(
    r'<script src="https://cdn\.jsdelivr\.net/npm/[a-z.-]+@\d+\.\d+\.\d+/[^"]+" '
    r'integrity="sha384-[A-Za-z0-9+/]{64}" crossorigin="anonymous" defer></script>'
)


@pytest.mark.spec("Layout", "Document shell")
def test_layout_renders_document_shell():
    html = str(ui.layout(title="Chat")[h.p["Hello"]])

    assert html.startswith("<!doctype html>")
    assert f"<title>Chat · {ui.APP_NAME}</title>" in html
    assert '<link rel="stylesheet" href="/static/app.css">' in html
    assert 'hx-boost="true"' in html
    assert "<p>Hello</p>" in html
    assert "<style" not in html
    assert "<script>" not in html


@pytest.mark.spec("Layout", "Pinned scripts")
def test_layout_pins_cdn_scripts_with_integrity():
    html = str(ui.layout(title="Chat"))

    assert len(PINNED_SCRIPT.findall(html)) == 2
    assert html.count("<script") == 2


@pytest.mark.spec("Not-found page", "Not-found content")
def test_not_found_page_links_home():
    html = str(ui.not_found_page())

    assert "404 — Not found" in html
    assert '<a href="/"' in html


@pytest.mark.spec("Button", "Defaults and attributes")
def test_button_defaults_and_passthrough_attributes():
    html = str(ui.button(hx_post="/messages", class_="w-full")["Send"])

    assert 'type="button"' in html
    assert 'hx-post="/messages"' in html
    assert "bg-black" in html
    assert "w-full" in html
    assert ">Send</button>" in html


@pytest.mark.spec("Button", "Secondary submit")
def test_button_secondary_variant():
    html = str(ui.button(variant="secondary", type="submit")["Go"])

    assert 'type="submit"' in html
    assert "hover:bg-zinc-100" in html


@pytest.mark.spec("Input field", "Derived id")
def test_input_label_is_bound_to_derived_id():
    html = str(ui.input_field(name="user[email]", label="Email", type="email", required=True))

    assert '<label for="input-user-email-"' in html
    assert 'id="input-user-email-"' in html
    assert 'name="user[email]"' in html
    assert 'type="email"' in html
    assert "required" in html


@pytest.mark.spec("Input field", "Given id")
def test_input_label_is_bound_to_given_id():
    html = str(ui.input_field(name="email", label="Email", id="email"))

    assert '<label for="email"' in html
    assert 'id="email"' in html


@pytest.mark.spec("Card", "With and without a title")
def test_card_with_and_without_title():
    titled = str(ui.card(title="Plan")["Free"])
    untitled = str(ui.card["Free"])

    assert "<section" in titled
    assert ">Plan</h2>" in titled
    assert "Free" in titled
    assert "<h2" not in untitled
    assert "Free" in untitled


@pytest.mark.spec("Badge", "Variants")
def test_badge_variants():
    assert "border-black bg-white" in str(ui.badge["x"])
    assert "bg-black text-white" in str(ui.badge(variant="solid")["x"])
    assert "border-zinc-300" in str(ui.badge(variant="muted")["x"])


@pytest.mark.spec("Modal", "Popover dialog")
def test_modal_is_native_popover_dialog():
    html = str(ui.modal(id="confirm", title="Sure?")["Body"])

    assert '<dialog id="confirm" popover' in html
    assert 'aria-labelledby="confirm-title"' in html
    assert 'popovertarget="confirm" popovertargetaction="hide"' in html
    assert "Body" in html


@pytest.mark.spec("Escaping", "Script text is escaped")
def test_content_is_html_escaped():
    html = str(ui.card(title="<script>alert(1)</script>"))

    assert "<script>" not in html
    assert "&lt;script&gt;" in html
