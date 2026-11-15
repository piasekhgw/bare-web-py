# frozen_string_literal: true

require "test_helper"

class AppConfigTest < Minitest::Test
  def test_env_var_reads_environment
    with_env("RACK_ENV" => "production", "BARE_TEST_SETTING" => "set") do
      assert_equal "set", AppConfig.env_var("BARE_TEST_SETTING", development: "fallback")
    end
  end

  def test_env_var_falls_back_outside_production
    with_env("RACK_ENV" => "development", "BARE_TEST_SETTING" => nil) do
      assert_equal "fallback", AppConfig.env_var("BARE_TEST_SETTING", development: "fallback")
    end
  end

  def test_env_var_is_required_in_production
    with_env("RACK_ENV" => "production", "BARE_TEST_SETTING" => nil) do
      error = assert_raises(KeyError) { AppConfig.env_var("BARE_TEST_SETTING", development: "fallback") }
      assert_includes error.message, "BARE_TEST_SETTING"
    end
  end

  private

  def with_env(values)
    saved = values.keys.to_h { [it, ENV[it]] }
    values.each { |name, value| ENV[name] = value }
    yield
  ensure
    saved.each { |name, value| ENV[name] = value }
  end
end
