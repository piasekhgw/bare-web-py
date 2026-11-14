# frozen_string_literal: true

require "rake/testtask"

SAMPLE_APP_DIR = File.expand_path("sample_app", __dir__)

Rake::TestTask.new(:test) do |t|
  t.libs << "test" << "lib"
  t.test_files = FileList["test/**/*_test.rb"]
  t.warning = false
end

namespace :sample_app do
  desc "Regenerate sample_app/ from lib/bare/templates/app (keeps Gemfile.lock and build output)"
  task :generate do
    require "tmpdir"
    require_relative "lib/bare/app_generator"

    Dir.mktmpdir do |tmp|
      staging = File.join(tmp, "sample_app")
      Bare::AppGenerator.new(name: "sample_app", destination: staging, bare_path: "..").generate
      FileUtils.mkdir_p(SAMPLE_APP_DIR)
      FileUtils.cp_r("#{staging}/.", SAMPLE_APP_DIR)
    end
    puts "Regenerated sample_app/"
  end

  desc "Run sample_app's own test suite (needs PostgreSQL)"
  task :test do
    require "bundler"
    Bundler.with_unbundled_env do
      sh "bundle install --quiet && bundle exec rake test", chdir: SAMPLE_APP_DIR
    end
  end
end

task default: :test
