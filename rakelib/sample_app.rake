# frozen_string_literal: true

SAMPLE_APP_DIR = File.expand_path("../sample_app", __dir__)

namespace :sample_app do
  desc "Regenerate sample_app/ from lib/bare/templates (app + every feature; keeps Gemfile.lock and build output)"
  task :generate do
    require "tmpdir"
    require_relative "sample_app_builder"

    Dir.mktmpdir do |tmp|
      staging = File.join(tmp, "sample_app")
      SampleAppBuilder.build(staging)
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
