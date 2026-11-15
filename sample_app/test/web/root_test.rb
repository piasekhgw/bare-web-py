# frozen_string_literal: true

require "test_helper"

class RootTest < Minitest::Test
  include Rack::Test::Methods

  def app
    App.freeze.app
  end

  def test_root_renders_layout_with_htmx
    get "/"

    assert_equal 200, last_response.status
    assert_equal "text/html; charset=utf-8", last_response.headers["content-type"]
    body = last_response.body
    assert body.start_with?("<!doctype html>")
    assert_includes body, %(hx-boost="true")
    assert_includes body, %(hx-swap="innerHTML transition:true")
    assert_includes body, %(href="/assets/app.css")
    assert_includes body, "<dialog"
  end

  def test_cdn_scripts_are_pinned_with_sri
    get "/"

    scripts = last_response.body.scan(/<script[^>]*>/)
    assert_equal 2, scripts.size
    scripts.each do |tag|
      assert_match(/src="https:\/\/cdn\.jsdelivr\.net\/npm\/[a-z.-]+@\d+\.\d+\.\d+\//, tag)
      assert_match(/integrity="sha384-[A-Za-z0-9+\/]{64}"/, tag)
      assert_includes tag, %(crossorigin="anonymous")
    end
  end

  def test_security_headers
    get "/"

    assert_equal "nosniff", last_response.headers["x-content-type-options"]
    assert_equal "DENY", last_response.headers["x-frame-options"]
    assert_equal "strict-origin-when-cross-origin", last_response.headers["referrer-policy"]
  end

  def test_unknown_path_returns_not_found_page
    get "/does-not-exist"

    assert_equal 404, last_response.status
    assert_includes last_response.body, "404"
    assert_includes last_response.body, %(hx-boost="true")
  end

  def test_app_context_is_initialized
    get "/"

    assert_equal({ account_id: nil }, last_request.env["app.context"])
    assert_predicate last_request.env["app.context"], :frozen?
  end
end
