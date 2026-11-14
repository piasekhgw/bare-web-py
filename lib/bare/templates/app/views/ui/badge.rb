# frozen_string_literal: true

require "phlex"

module Views
  module UI
    # Small inline label, e.g. for a status.
    #
    #   render ::Views::UI::Badge.new(variant: :solid) { "NEW" }
    class Badge < Phlex::HTML
      VARIANTS = {
        default: "border-black bg-white text-black",
        solid: "border-black bg-black text-white",
        muted: "border-zinc-300 bg-white text-zinc-600"
      }.freeze

      def initialize(variant: :default, **attrs)
        @variant_classes = VARIANTS.fetch(variant)
        @attrs = attrs
      end

      def view_template(&)
        span(
          **mix({ class: "inline-flex items-center border px-2 py-0.5 text-xs font-medium uppercase #{@variant_classes}" }, @attrs),
          &
        )
      end
    end
  end
end
