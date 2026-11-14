# frozen_string_literal: true

require "phlex"

module Views
  module UI
    # Wireframe button. Extra attributes (hx_post:, popovertarget:, class:, ...)
    # are passed through; classes are appended to the defaults.
    #
    #   render ::Views::UI::Button.new(variant: :secondary, hx_post: "/chat/messages") { "Send" }
    class Button < Phlex::HTML
      BASE = "inline-flex cursor-pointer items-center justify-center gap-2 border border-black px-4 py-2 " \
             "text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 " \
             "focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50"

      VARIANTS = {
        primary: "bg-black text-white hover:bg-zinc-800",
        secondary: "bg-white text-black hover:bg-zinc-100"
      }.freeze

      def initialize(variant: :primary, type: "button", **attrs)
        @variant_classes = VARIANTS.fetch(variant)
        @type = type
        @attrs = attrs
      end

      def view_template(&)
        button(**mix({ type: @type, class: "#{BASE} #{@variant_classes}" }, @attrs), &)
      end
    end
  end
end
