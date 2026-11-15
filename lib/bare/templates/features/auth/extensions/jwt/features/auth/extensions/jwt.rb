# frozen_string_literal: true

# auth/jwt extension (`bare extend auth jwt`): JSON API login with JSON Web
# Tokens (Rodauth :jwt and :jwt_refresh). HTML pages and the cookie session
# keep working; requests with a JSON body or an Authorization header get JSON.
#
#   POST /auth/login {"login": ..., "password": ...}
#     -> {"access_token": ..., "refresh_token": ...}
#   API requests send "Authorization: Bearer <access_token>" (valid 30 minutes).
#   POST /auth/jwt-refresh {"refresh_token": ...} with the current access token
#     -> a new pair; each refresh token works once and expires after 14 days.
#
# Setup notes:
# 1. `bundle add jwt`.
# 2. Set JWT_SECRET in production (at least 64 bytes).
# 3. To pass the token's account to features, read it in the Host's
#    helpers/context.rb:
#      account_id: session["account_id"] || Features::Auth.account_id_from_token(env)

begin
  require "jwt"
rescue LoadError
  raise LoadError, "the auth/jwt extension (features/auth/extensions/jwt.rb) needs the jwt gem: bundle add jwt"
end

module Features
  module Auth
    class App
      # The content type Rodauth treats as JSON (Roda's default, /json/, is too loose).
      plugin :json_parser, content_type_regexp: %r{\Aapplication/(?:vnd\.api\+)?json\b}i

      # Adds to the configuration in app.rb. render: false again, or Rodauth
      # would load Roda's :render plugin.
      plugin :rodauth, render: false, json: true do
        enable :jwt, :jwt_refresh

        jwt_secret AppConfig.env_var("JWT_SECRET", development: "development-only-jwt-secret")
      end

      # JSON requests get Rodauth's JSON response instead of a Phlex page
      # (render_page in app.rb), e.g. {"error": ..., "field-error": [...]}.
      module JsonPages
        def render_page(view) = use_json? ? return_json_response : super
      end
      rodauth.prepend(JsonPages)
    end

    # Public API: the account id of a valid, unexpired
    # "Authorization: Bearer <access_token>" header in a Rack env, or nil.
    def self.account_id_from_token(env)
      rodauth = App.new(env).rodauth
      rodauth.session_value if rodauth.valid_jwt?
    end
  end
end
