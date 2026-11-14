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
end
