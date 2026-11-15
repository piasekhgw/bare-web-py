# frozen_string_literal: true

require "test_helper"

class AuthJwtTest < Minitest::Test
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

  def test_json_login_returns_tokens
    account_id = create_account

    post_json "/auth/login", { "login" => EMAIL, "password" => PASSWORD }

    assert_equal 200, last_response.status, last_response.body
    assert_equal "application/json", last_response.content_type
    assert_equal json["access_token"], last_response.headers["authorization"]
    assert_equal account_id, Features::Auth.account_id_from_token(env_with(json["access_token"]))
    assert json["refresh_token"]
  end

  def test_json_login_with_wrong_password
    create_account

    post_json "/auth/login", { "login" => EMAIL, "password" => "wrong password" }

    assert_equal 401, last_response.status
    assert_equal "invalid password", json["field-error"].last
  end

  def test_refresh_rotates_tokens
    account_id = create_account
    post_json "/auth/login", { "login" => EMAIL, "password" => PASSWORD }
    access_token, refresh_token = json.values_at("access_token", "refresh_token")

    post_json "/auth/jwt-refresh", { "refresh_token" => refresh_token }, token: access_token

    assert_equal 200, last_response.status, last_response.body
    refute_equal refresh_token, json["refresh_token"]
    assert_equal account_id, Features::Auth.account_id_from_token(env_with(json["access_token"]))

    post_json "/auth/jwt-refresh", { "refresh_token" => refresh_token }, token: json["access_token"]
    assert_equal 400, last_response.status
  end

  def test_account_id_from_token_rejects_missing_and_forged_tokens
    account_id = create_account
    forged = JWT.encode({ "account_id" => account_id }, "not the secret", "HS256")

    assert_nil Features::Auth.account_id_from_token(Rack::MockRequest.env_for("/"))
    assert_nil Features::Auth.account_id_from_token(env_with("not a token"))
    assert_nil Features::Auth.account_id_from_token(env_with(forged))
  end

  private

  def create_account
    id = DB[:accounts].insert(email: EMAIL)
    DB[:account_password_hashes].insert(id:, password_hash: BCrypt::Password.create(PASSWORD))
    id
  end

  def post_json(path, body, token: nil)
    headers = { "CONTENT_TYPE" => "application/json", "HTTP_ACCEPT" => "application/json" }
    headers["HTTP_AUTHORIZATION"] = "Bearer #{token}" if token
    post path, JSON.generate(body), headers
  end

  def json
    JSON.parse(last_response.body)
  end

  def env_with(token)
    Rack::MockRequest.env_for("/", "HTTP_AUTHORIZATION" => "Bearer #{token}")
  end
end
