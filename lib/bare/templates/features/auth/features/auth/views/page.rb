# frozen_string_literal: true

require "phlex"
require_relative "../../../views/layout"
require_relative "../../../views/ui/button"
require_relative "../../../views/ui/card"
require_relative "../../../views/ui/input"

module Features
  module Auth
    module Views
      # Base class for the auth pages: layout, flash messages and form helpers.
      # Field names, paths, labels and messages come from the Rodauth object.
      class Page < Phlex::HTML
        def initialize(rodauth:)
          @rodauth = rodauth
        end

        private

        def page(title, &)
          render ::Views::Layout.new(title:) do
            render ::Views::UI::Card.new(title:) do
              flash_messages
              yield
            end
          end
        end

        def flash_messages
          notice = @rodauth.flash[@rodauth.flash_notice_key]
          error = @rodauth.flash[@rodauth.flash_error_key]
          p(class: "border border-black p-2 text-sm", role: "status") { notice } if notice
          p(class: "border border-black bg-black p-2 text-sm text-white", role: "alert") { error } if error
        end

        # hx-boost is off: htmx does not swap 4xx responses, which would hide
        # Rodauth's validation errors (401/422).
        def auth_form(action, button:)
          form(action:, method: "post", class: "flex flex-col gap-4", hx_boost: "false") do
            raw(safe(@rodauth.csrf_tag(action)))
            yield if block_given?
            div { render ::Views::UI::Button.new(type: "submit") { button } }
          end
        end

        def field(param, label, type: "text", autocomplete: nil)
          error = @rodauth.field_error(param)
          attrs = { required: true, autocomplete: }
          attrs[:value] = @rodauth.param(param) unless type == "password"
          attrs.merge!(aria_invalid: "true", aria_describedby: "#{param}-error") if error

          render ::Views::UI::Input.new(name: param, label:, type:, **attrs)
          p(id: "#{param}-error", class: "text-sm font-medium") { "Error: #{error}" } if error
        end

        def links(*items)
          nav(class: "flex flex-wrap gap-4") do
            items.each { |href, text| a(href:, class: "text-sm underline hover:bg-zinc-100") { text } }
          end
        end
      end
    end
  end
end
