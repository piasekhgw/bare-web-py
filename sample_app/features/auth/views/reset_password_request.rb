# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      class ResetPasswordRequest < Page
        def view_template
          page(@rodauth.reset_password_request_page_title) do
            p(class: "text-sm") { "Enter your email and we will send you a link to choose a new password." }
            auth_form(@rodauth.reset_password_request_path, button: @rodauth.reset_password_request_button) do
              field(@rodauth.login_param, @rodauth.login_label, type: "email", autocomplete: "email")
            end
            links([@rodauth.login_path, "Back to log in"])
          end
        end
      end
    end
  end
end
