# frozen_string_literal: true

require "phlex"
require_relative "layout"
require_relative "ui/card"

module Views
  class NotFound < Phlex::HTML
    def view_template
      render Layout.new(title: "Not found") do
        render UI::Card.new(title: "404 — Not found") do
          p(class: "text-sm") { "The page you are looking for does not exist." }
          div { a(href: "/", class: "text-sm underline hover:bg-zinc-100") { "Back home" } }
        end
      end
    end
  end
end
