# frozen_string_literal: true

require_relative "models"

module Features
  module Auth
    # Public API: plain values only, never Sequel::Model instances.

    # { id:, email: } for an account id (e.g. env["app.context"][:account_id]), or nil.
    def self.find_account(account_id)
      account = account_id && Account[account_id]
      account && { id: account.id, email: account.email }.freeze
    end
  end
end
