# frozen_string_literal: true

# Refresh tokens of the auth/jwt extension (Rodauth's default table name).
Sequel.migration do
  change do
    create_table(:account_jwt_refresh_keys) do
      primary_key :id, type: :Bignum
      foreign_key :account_id, :accounts, null: false, type: :Bignum, on_delete: :cascade, index: true
      String :key, null: false
      DateTime :deadline, null: false, default: Sequel.lit("CURRENT_TIMESTAMP + interval '14 days'")
    end
  end
end
