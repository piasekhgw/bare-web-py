# frozen_string_literal: true

require "test_helper"

class UITest < Minitest::Test
  def test_button_defaults_and_passthrough_attributes
    html = Views::UI::Button.new(hx_post: "/messages", class: "w-full").call { "Send" }

    assert_includes html, %(type="button")
    assert_includes html, %(hx-post="/messages")
    assert_includes html, "bg-black"
    assert_includes html, "w-full"
    assert_includes html, ">Send</button>"
  end

  def test_button_secondary_variant
    html = Views::UI::Button.new(variant: :secondary, type: "submit").call { "Go" }

    assert_includes html, %(type="submit")
    assert_includes html, "hover:bg-zinc-100"
  end

  def test_input_label_is_bound_to_field
    html = Views::UI::Input.new(name: "user[email]", label: "Email", type: "email", required: true).call

    assert_includes html, %(<label for="input-user-email-")
    assert_includes html, %(id="input-user-email-")
    assert_includes html, %(name="user[email]")
    assert_includes html, %(type="email")
    assert_includes html, "required"
  end

  def test_card_with_title_and_content
    html = Views::UI::Card.new(title: "Plan").call { "Free" }

    assert_includes html, "<section"
    assert_includes html, ">Plan</h2>"
    assert_includes html, "Free"
  end

  def test_badge_variants
    assert_includes Views::UI::Badge.new.call { "x" }, "border-black"
    assert_includes Views::UI::Badge.new(variant: :solid).call { "x" }, "bg-black text-white"
    assert_includes Views::UI::Badge.new(variant: :muted).call { "x" }, "border-zinc-300"
  end

  def test_modal_is_native_popover_dialog
    html = Views::UI::Modal.new(id: "confirm", title: "Sure?").call { "Body" }

    assert_includes html, %(<dialog id="confirm" popover)
    assert_includes html, %(aria-labelledby="confirm-title")
    assert_includes html, %(popovertarget="confirm" popovertargetaction="hide")
    assert_includes html, "Body"
  end

  def test_content_is_html_escaped
    html = Views::UI::Card.new(title: "<script>alert(1)</script>").call

    refute_includes html, "<script>"
    assert_includes html, "&lt;script&gt;"
  end
end
