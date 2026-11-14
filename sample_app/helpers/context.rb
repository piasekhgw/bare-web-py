# frozen_string_literal: true

class App
  private

  # Request context the Host passes to modules via env["app.context"].
  # Modules read it as a plain, frozen Hash and never build it themselves.
  # Glue code: later phases fill it from Modules::Auth.
  def context(user_id: nil)
    { user_id: }.freeze
  end
end
