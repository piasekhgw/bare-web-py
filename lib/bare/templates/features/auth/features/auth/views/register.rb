# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      class Register < Page
        def view_template
          page(@rodauth.create_account_page_title) do
            auth_form(@rodauth.create_account_path, button: @rodauth.create_account_button) do
              field(@rodauth.login_param, @rodauth.login_label, type: "email", autocomplete: "email")
              field(@rodauth.password_param, @rodauth.password_label, type: "password", autocomplete: "new-password")
              if @rodauth.require_password_confirmation?
                field(@rodauth.password_confirm_param, @rodauth.password_confirm_label,
                  type: "password", autocomplete: "new-password")
              end
            end
            links([@rodauth.login_path, "Already have an account? Log in"])
          end
        end
      end
    end
  end
end
