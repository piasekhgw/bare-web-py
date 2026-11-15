# frozen_string_literal: true

require "roda"
require_relative "../../app_config"
require_relative "../../db"
require_relative "auth"
require_relative "views/account"
require_relative "views/login"
require_relative "views/logout"
require_relative "views/register"
require_relative "views/reset_password"
require_relative "views/reset_password_request"

module Features
  module Auth
    # Login, logout, registration and password reset (Rodauth), with every
    # page rendered by Phlex. Mounted by the Host in routes/auth.rb; all paths
    # are relative to the mount point, so it works under any prefix.
    class App < Roda
      # The session belongs to the Host (Roda :sessions, JSON cookie), so
      # Rodauth must use string keys: session["account_id"].
      opts[:sessions_convert_symbols] = true

      # "/auth/" and "/auth" both reach the account page.
      plugin :slash_path_empty

      # render: false — no ERB templates; every Rodauth view is overridden below.
      plugin :rodauth, render: false do
        enable :login, :logout, :create_account, :reset_password

        db DB
        hmac_secret AppConfig.env_var("RODAUTH_HMAC_SECRET", development: "development-only-rodauth-hmac-secret")
        # Host name used in e-mailed links; never taken from the request.
        domain AppConfig.env_var("APP_DOMAIN", development: "localhost")
        prefix { request.script_name }
        default_redirect { prefix }
        # Logged-in users visiting login, registration or password reset go to the account page.
        already_logged_in { redirect default_redirect }

        # Password hashes are checked in Ruby (bcrypt), not by database functions.
        use_database_authentication_functions? false
        convert_token_id_to_integer? true
        login_label "Email"
        require_login_confirmation? false
        password_minimum_length 8
        normalize_login { |login| login.strip.downcase }

        login_view { render_page(Views::Login) }
        logout_view { render_page(Views::Logout) }
        create_account_view { render_page(Views::Register) }
        reset_password_request_view { render_page(Views::ResetPasswordRequest) }
        reset_password_view { render_page(Views::ResetPassword) }
        # Rodauth would render a reset form under a failed login; Views::Login links to it instead.
        login_failed_reset_password_request_form { "" }

        # Every *_view renders through here, so an extension can answer differently (e.g. JSON).
        auth_class_eval do
          def render_page(view) = view.new(rodauth: self).call
        end

        reset_password_email_body do
          <<~TEXT
            Someone asked to reset the password for #{email_to}.
            Open this link within 24 hours to choose a new one:

            #{reset_password_email_link}

            If it was not you, ignore this e-mail.
          TEXT
        end
      end

      route do |r|
        r.rodauth

        r.is do
          r.get do
            account = Auth.find_account(env.fetch("app.context")[:account_id])
            Views::Account.new(rodauth:, account:).call
          end
        end
      end

      # Extensions (`bare extend auth <extension>`) re-open this class, e.g. to
      # enable more Rodauth features; see the notes at the top of each file.
      Dir[File.join(__dir__, "extensions", "*.rb")].sort.each { require it }
    end
  end
end
