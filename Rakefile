# frozen_string_literal: true

require "rake/testtask"

# sample_app:* tasks live in rakelib/sample_app.rake (loaded automatically by Rake).

Rake::TestTask.new(:test) do |t|
  t.libs << "test" << "lib"
  t.test_files = FileList["test/*_test.rb"]
  t.warning = false
end

task default: :test
