# frozen_string_literal: true

require "phlex"

module Views
  module UI
    # Native <dialog> driven by the Popover API (no JavaScript).
    # Open it with any button pointing at its id:
    #
    #   render ::Views::UI::Button.new(popovertarget: "confirm") { "Open" }
    #   render ::Views::UI::Modal.new(id: "confirm", title: "Are you sure?") { p { "..." } }
    class Modal < Phlex::HTML
      def initialize(id:, title:)
        @id = id
        @title = title
      end

      def view_template(&block)
        dialog(
          id: @id,
          popover: true,
          aria_labelledby: "#{@id}-title",
          # `open:block` (matches :popover-open) keeps the dialog visible while it lacks [open].
          class: "m-auto w-full max-w-md border border-black bg-white p-0 text-black open:block backdrop:bg-black/50"
        ) do
          div(class: "flex items-center justify-between gap-4 border-b border-black p-4") do
            h2(id: "#{@id}-title", class: "text-base font-semibold") { @title }
            button(
              type: "button",
              popovertarget: @id,
              popovertargetaction: "hide",
              aria_label: "Close",
              class: "cursor-pointer border border-black px-2 text-sm hover:bg-zinc-100"
            ) { "×" }
          end
          div(class: "flex flex-col gap-4 p-4") { yield if block }
        end
      end
    end
  end
end
