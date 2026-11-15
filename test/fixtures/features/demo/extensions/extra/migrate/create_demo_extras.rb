# frozen_string_literal: true

Sequel.migration do
  change do
    create_table(:demo_extras) do
      primary_key :id
    end
  end
end
