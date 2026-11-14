# frozen_string_literal: true

class App
  private

  # Request context the Host passes to features via env["app.context"].
  # Features read it as a plain, frozen Hash and never build it themselves.
  # Glue code: later phases fill it from Features::Auth.
  def context(user_id: nil)
    { user_id: }.freeze
  end
end
