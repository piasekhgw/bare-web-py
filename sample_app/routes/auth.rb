# frozen_string_literal: true

require_relative "../features/auth/app"

# Mounts Features::Auth at /auth. On login it stores session["account_id"],
# which the Host's `context` (helpers/context.rb) passes on as :account_id.
class App
  hash_branch("auth") do |r|
    r.run Features::Auth::App
  end
end
