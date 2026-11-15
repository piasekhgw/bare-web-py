# frozen_string_literal: true

class App
  private

  # Request context the Host passes to features via env["app.context"].
  # Features read it as a plain, frozen Hash and never build it themselves.
  # session["account_id"] is written by Features::Auth (Rodauth) on login.
  def context
    { account_id: session["account_id"] }.freeze
  end
end
