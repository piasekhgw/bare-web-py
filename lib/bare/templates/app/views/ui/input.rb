# frozen_string_literal: true

require "phlex"

module Views
  module UI
    # Labelled wireframe text input. Extra attributes go to the <input>.
    #
    #   render ::Views::UI::Input.new(name: "email", label: "Email", type: "email", required: true)
    class Input < Phlex::HTML
      def initialize(name:, label:, type: "text", id: nil, **attrs)
        @name = name
        @label = label
        @type = type
        @id = id || "input-#{name.to_s.gsub(/[^A-Za-z0-9_-]/, "-")}"
        @attrs = attrs
      end

      def view_template
        div(class: "flex flex-col gap-1") do
          label(for: @id, class: "text-sm font-medium") { @label }
          input(
            **mix(
              {
                id: @id,
                name: @name,
                type: @type,
                class: "border border-black bg-white px-3 py-2 text-sm placeholder:text-zinc-400 " \
                       "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black"
              },
              @attrs
            )
          )
        end
      end
    end
  end
end
