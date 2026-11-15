# frozen_string_literal: true

# Rodauth's default table names (accounts, account_password_hashes,
# account_password_reset_keys). Other features link to an account through a
# plain `account_id` column, never a foreign key.
#
# created_at/updated_at: accounts and password hashes carry both. updated_at is
# kept by a database trigger because Rodauth updates rows with plain datasets,
# which bypass Sequel model hooks. Reset keys are short-lived tokens, so they
# only have their own deadline and email_last_sent.
Sequel.migration do
  up do
    # Case-insensitive e-mail column (a trusted extension since PostgreSQL 13).
    run "CREATE EXTENSION IF NOT EXISTS citext"

    # Shared by every table with an updated_at column (any feature may reuse it).
    run <<~SQL
      CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
      BEGIN
        NEW.updated_at = CURRENT_TIMESTAMP;
        RETURN NEW;
      END;
      $$ LANGUAGE plpgsql
    SQL

    create_table(:accounts) do
      primary_key :id, type: :Bignum
      citext :email, null: false, unique: true
      constraint :valid_email, email: /^[^,;@ \r\n]+@[^,@; \r\n]+\.[^,@; \r\n]+$/
      DateTime :created_at, null: false, default: Sequel::CURRENT_TIMESTAMP
      DateTime :updated_at, null: false, default: Sequel::CURRENT_TIMESTAMP
    end

    create_table(:account_password_hashes) do
      foreign_key :id, :accounts, primary_key: true, type: :Bignum, on_delete: :cascade
      String :password_hash, null: false
      DateTime :created_at, null: false, default: Sequel::CURRENT_TIMESTAMP
      DateTime :updated_at, null: false, default: Sequel::CURRENT_TIMESTAMP
    end

    %i[accounts account_password_hashes].each do |table|
      run "CREATE TRIGGER set_updated_at BEFORE UPDATE ON #{table} " \
          "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    end

    create_table(:account_password_reset_keys) do
      foreign_key :id, :accounts, primary_key: true, type: :Bignum, on_delete: :cascade
      String :key, null: false
      DateTime :deadline, null: false, default: Sequel.lit("CURRENT_TIMESTAMP + interval '1 day'")
      DateTime :email_last_sent, null: false, default: Sequel::CURRENT_TIMESTAMP
    end
  end

  # The citext extension and set_updated_at() stay: other tables may use them.
  down do
    drop_table(:account_password_reset_keys, :account_password_hashes, :accounts)
  end
end
