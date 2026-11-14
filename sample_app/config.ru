# frozen_string_literal: true
# Run with: bundle exec falcon serve --bind http://localhost:9292

RubyVM::YJIT.enable if defined?(RubyVM::YJIT)

require_relative "app"

run App.freeze.app
