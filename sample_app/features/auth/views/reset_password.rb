# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      # Reached from the e-mailed link; the reset key is kept in the session.
      class ResetPassword < Page
        def view_template
          page(@rodauth.reset_password_page_title) do
            auth_form(@rodauth.reset_password_path, button: @rodauth.reset_password_button) do
              field(@rodauth.password_param, @rodauth.password_label, type: "password", autocomplete: "new-password")
              if @rodauth.require_password_confirmation?
                field(@rodauth.password_confirm_param, @rodauth.password_confirm_label,
                  type: "password", autocomplete: "new-password")
              end
            end
          end
        end
      end
    end
  end
end
