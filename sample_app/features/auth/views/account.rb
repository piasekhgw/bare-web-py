# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      # The feature's root page. `account` comes from Features::Auth.find_account
      # with env["app.context"][:account_id], so it shows what the Host passes on.
      class Account < Page
        def initialize(rodauth:, account:)
          super(rodauth:)
          @account = account
        end

        def view_template
          page("Account") do
            if @account
              p(class: "text-sm") { "Logged in as #{@account[:email]}." }
              links([@rodauth.logout_path, "Log out"])
            else
              p(class: "text-sm") { "You are not logged in." }
              links([@rodauth.login_path, "Log in"], [@rodauth.create_account_path, "Create account"])
            end
          end
        end
      end
    end
  end
end
