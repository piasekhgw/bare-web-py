# frozen_string_literal: true

require "test_helper"

class DatabaseTest < Minitest::Test
  def test_database_is_reachable
    assert_equal 1, DB.get(1)
  end

  def test_migration_filenames_use_utc_timestamps
    Dir[File.expand_path("../../migrate/*.rb", __dir__)].each do |path|
      assert_match(/\A\d{14}_[a-z0-9_]+\.rb\z/, File.basename(path),
        "Migrations must be named <YYYYMMDDHHMMSS>_<snake_case>.rb (use rake db:new_migration[name])")
    end
  end
end
