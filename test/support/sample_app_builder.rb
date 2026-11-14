# frozen_string_literal: true

require_relative "../../lib/bare"

# Builds sample_app/: `bare new` plus every available feature. Shared by
# `rake sample_app:generate` and the drift test. Fixed install times keep
# feature migration filenames deterministic.
module SampleAppBuilder
  BASE_TIME = Time.utc(2026, 1, 1)

  def self.build(destination)
    Bare::AppGenerator.new(name: "sample_app", destination:, bare_path: "..").generate
    Bare::FeatureInstaller.available.each_with_index do |name, index|
      Bare::FeatureInstaller.new(name:, app_root: destination, time: BASE_TIME + (index * 60)).install
    end
  end
end
