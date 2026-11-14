# frozen_string_literal: true

require "phlex"

module Views
  module UI
    # Bordered wireframe container with an optional heading.
    #
    #   render ::Views::UI::Card.new(title: "Title") { p { "Body" } }
    class Card < Phlex::HTML
      def initialize(title: nil, **attrs)
        @title = title
        @attrs = attrs
      end

      def view_template(&block)
        section(**mix({ class: "flex flex-col gap-4 border border-black bg-white p-4" }, @attrs)) do
          h2(class: "text-base font-semibold") { @title } if @title
          yield if block
        end
      end
    end
  end
end
