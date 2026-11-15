# frozen_string_literal: true

# Single source of the application's identity. `bare new <app_name>` rewrites
# NAME; everything else (database names, page titles) is derived from it.
module AppConfig
  NAME = "sample_app"

  # Default local database URL for an environment, e.g. "my_app_development".
  # Production (and any non-local setup) sets DATABASE_URL instead.
  def self.default_database_url(environment)
    "postgres://localhost/#{NAME.tr("-", "_")}_#{environment}"
  end

  # "development" (default), "test" or "production", from RACK_ENV.
  def self.env = ENV.fetch("RACK_ENV", "development")

  def self.production? = env == "production"

  # Reads a setting from ENV. Outside production a missing variable falls back
  # to `development:`; in production it raises at boot, so secrets and domains
  # are never silently left at their development values.
  def self.env_var(name, development:)
    ENV.fetch(name) do
      raise KeyError, "#{name} must be set when RACK_ENV=production" if production?

      development
    end
  end
end
