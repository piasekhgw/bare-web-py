# frozen_string_literal: true

require_relative "../lib/bare"

# Builds sample_app/: `bare new` plus every available feature and extension.
# Shared by `rake sample_app:generate` and the drift test. Fixed install times
# keep migration filenames deterministic.
module SampleAppBuilder
  BASE_TIME = Time.utc(2026, 1, 1)
  # What extensions' setup notes ask users to add to the Gemfile (`bundle add`).
  EXTENSION_GEMS = { %w[auth jwt] => "jwt" }.freeze

  def self.build(destination)
    Bare::AppGenerator.new(name: "sample_app", destination:, bare_path: "..").generate
    time = BASE_TIME
    Bare::FeatureInstaller.available.each do |name|
      Bare::FeatureInstaller.new(name:, app_root: destination, time:).install
      time += 60
      Bare::FeatureInstaller.extensions(name).each do |extension|
        Bare::FeatureInstaller.new(name:, extension:, app_root: destination, time:).install
        time += 60
        gem = EXTENSION_GEMS.fetch([name, extension], nil)
        File.write(File.join(destination, "Gemfile"), %(\ngem "#{gem}"\n), mode: "a") if gem
      end
    end
  end
end
