# frozen_string_literal: true

require_relative "../app_config"

ENV["RACK_ENV"] = "test"
ENV["DATABASE_URL"] = ENV.fetch("TEST_DATABASE_URL") { AppConfig.default_database_url(:test) }

require "minitest/autorun"
require "rack/test"

require_relative "../app"
