# frozen_string_literal: true

require "phlex"
require_relative "../app_config"
require_relative "layout"
require_relative "ui/badge"
require_relative "ui/button"
require_relative "ui/card"
require_relative "ui/input"
require_relative "ui/modal"

module Views
  # Landing page that doubles as a showcase of the shared Views::UI components.
  class Home < Phlex::HTML
    def view_template
      render Layout.new(title: "Home") do
        header(class: "flex items-center justify-between gap-4 border-b border-black pb-4") do
          h1(class: "text-xl font-bold") { AppConfig::NAME }
          render UI::Badge.new(variant: :muted) { "Host" }
        end

        render UI::Card.new(title: "Buttons") do
          div(class: "flex flex-wrap gap-2") do
            render UI::Button.new { "Primary" }
            render UI::Button.new(variant: :secondary) { "Secondary" }
            render UI::Button.new(disabled: true) { "Disabled" }
          end
        end

        render UI::Card.new(title: "Badges") do
          div(class: "flex flex-wrap gap-2") do
            render UI::Badge.new { "Default" }
            render UI::Badge.new(variant: :solid) { "Solid" }
            render UI::Badge.new(variant: :muted) { "Muted" }
          end
        end

        render UI::Card.new(title: "Form") do
          form(action: "/", method: "get", class: "flex flex-col gap-4") do
            render UI::Input.new(name: "email", label: "Email", type: "email", placeholder: "you@example.com")
            render UI::Input.new(name: "password", label: "Password", type: "password")
            div { render UI::Button.new(type: "submit") { "Submit" } }
          end
        end

        render UI::Card.new(title: "Modal") do
          div { render UI::Button.new(variant: :secondary, popovertarget: "demo-modal") { "Open modal" } }
          render UI::Modal.new(id: "demo-modal", title: "Native dialog") do
            p(class: "text-sm") { "Opened with the Popover API. Press Esc or click outside to close." }
            div do
              render UI::Button.new(popovertarget: "demo-modal", popovertargetaction: "hide") { "Got it" }
            end
          end
        end
      end
    end
  end
end
