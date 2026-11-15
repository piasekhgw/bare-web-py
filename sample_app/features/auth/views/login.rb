# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      class Login < Page
        def view_template
          page(@rodauth.login_page_title) do
            auth_form(@rodauth.login_path, button: @rodauth.login_button) do
              field(@rodauth.login_param, @rodauth.login_label, type: "email", autocomplete: "email")
              field(@rodauth.password_param, @rodauth.password_label, type: "password", autocomplete: "current-password")
            end
            links(
              [@rodauth.create_account_path, "Create account"],
              [@rodauth.reset_password_request_path, @rodauth.reset_password_request_link_text]
            )
          end
        end
      end
    end
  end
end
