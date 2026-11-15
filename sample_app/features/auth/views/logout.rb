# frozen_string_literal: true

require_relative "page"

module Features
  module Auth
    module Views
      class Logout < Page
        def view_template
          page(@rodauth.logout_page_title) do
            auth_form(@rodauth.logout_path, button: @rodauth.logout_button)
          end
        end
      end
    end
  end
end
