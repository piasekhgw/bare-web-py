# frozen_string_literal: true

require "test_helper"

class AuthTest < Minitest::Test
  include Rack::Test::Methods

  EMAIL = "ada@example.com"
  PASSWORD = "correct horse"

  def app
    App.freeze.app
  end

  # Every test runs in a transaction that is rolled back afterwards.
  def run(...)
    result = nil
    DB.transaction(rollback: :always, auto_savepoint: true) { result = super }
    result
  end

  def setup
    Mail::TestMailer.deliveries.clear
  end

  def test_login_page
    get "/auth/login"

    assert_equal 200, last_response.status
    assert_includes last_response.body, %(action="/auth/login")
    assert_includes last_response.body, %(name="_csrf")
    assert_includes last_response.body, %(href="/auth/create-account")
    assert_includes last_response.body, %(href="/auth/reset-password-request")
    assert_equal "DENY", last_response.headers["x-frame-options"]
  end

  def test_account_page_when_logged_out
    get "/auth"

    assert_equal 200, last_response.status
    assert_includes last_response.body, "You are not logged in."
  end

  def test_updated_at_is_set_by_the_database_on_every_update
    long_ago = Time.new(2020, 1, 1) # timestamp columns have no zone: Sequel reads them as local time
    id = DB[:accounts].insert(email: EMAIL, created_at: long_ago, updated_at: long_ago)

    DB[:accounts].where(id:).update(email: "grace@example.com")

    row = DB[:accounts].first(id:)
    assert_equal long_ago, row[:created_at]
    assert_operator row[:updated_at], :>, long_ago
  end

  def test_register_logs_in_and_fills_app_context
    submit "/auth/create-account", "login" => " Ada@Example.com ", "password" => PASSWORD, "password-confirm" => PASSWORD
    assert_redirected_to "/auth"
    follow_redirect!
    assert_includes last_response.body, "Logged in as #{EMAIL}."

    get "/"
    account_id = last_request.env["app.context"][:account_id]
    assert_equal({ id: account_id, email: EMAIL }, Features::Auth.find_account(account_id))
    assert_predicate Features::Auth.find_account(account_id), :frozen?
  end

  def test_register_shows_errors
    submit "/auth/create-account", "login" => "not-an-email", "password" => "short", "password-confirm" => "short"

    assert_equal 422, last_response.status
    assert_includes last_response.body, %(aria-invalid="true")
  end

  def test_wrong_password
    create_account

    submit "/auth/login", "login" => EMAIL, "password" => "wrong password"

    assert_equal 401, last_response.status
    assert_includes last_response.body, "invalid password"
  end

  def test_login_and_logout
    create_account

    submit "/auth/login", "login" => EMAIL, "password" => PASSWORD
    assert_redirected_to "/auth"

    get "/auth/login"
    assert_redirected_to "/auth"

    submit "/auth/logout", {}
    assert_redirected_to "/auth/login"
    follow_redirect!
    assert_includes last_response.body, "You have been logged out"

    get "/"
    assert_nil last_request.env["app.context"][:account_id]
  end

  def test_reset_password
    create_account

    submit "/auth/reset-password-request", "login" => EMAIL
    assert_redirected_to "/auth"
    assert_equal [EMAIL], Mail::TestMailer.deliveries.last.to

    link = Mail::TestMailer.deliveries.last.body.to_s[%r{http://\S+/auth/reset-password\?key=\S+}]
    get URI(link).request_uri
    follow_redirect!
    assert_equal 200, last_response.status

    submit "/auth/reset-password", "password" => "new password", "password-confirm" => "new password"
    assert_redirected_to "/auth"

    submit "/auth/login", "login" => EMAIL, "password" => "new password"
    assert_redirected_to "/auth"
  end

  def test_database_rejects_invalid_email
    assert_raises(Sequel::CheckConstraintViolation) do
      DB.transaction(savepoint: true) { DB[:accounts].insert(email: "not-an-email") }
    end
  end

  def test_database_treats_emails_case_insensitively
    DB[:accounts].insert(email: EMAIL)

    assert_raises(Sequel::UniqueConstraintViolation) do
      DB.transaction(savepoint: true) { DB[:accounts].insert(email: EMAIL.upcase) }
    end
  end

  def test_find_account_without_account
    assert_nil Features::Auth.find_account(nil)
    assert_nil Features::Auth.find_account(0)
  end

  private

  def create_account
    id = DB[:accounts].insert(email: EMAIL)
    DB[:account_password_hashes].insert(id:, password_hash: BCrypt::Password.create(PASSWORD))
  end

  # GETs the form (rendering its view) and POSTs it back with its CSRF token.
  def submit(path, params)
    get path
    token = last_response.body[/name="_csrf" value="([^"]+)"/, 1]
    post path, params.merge("_csrf" => token)
  end

  def assert_redirected_to(path)
    assert_equal 302, last_response.status, last_response.body
    assert_equal path, last_response.location
  end
end
