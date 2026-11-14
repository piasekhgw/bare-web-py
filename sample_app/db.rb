# frozen_string_literal: true

require "sequel"
require_relative "app_config"

# Database connection only (no models), so rake tasks and migrations can load it.

# Falcon serves each request in its own Fiber. This makes Sequel track
# connections per Fiber (instead of per Thread) so concurrent requests
# never share a connection. It must be loaded before connecting.
Sequel.extension :fiber_concurrency

# On macOS, libpq probes GSSAPI (Kerberos.framework) on connect, which crashes
# inside processes forked by Falcon. Local macOS development never needs GSS.
driver_options = RUBY_PLATFORM.include?("darwin") ? { gssencmode: "disable" } : {}

DB = Sequel.connect(
  ENV.fetch("DATABASE_URL") { AppConfig.default_database_url(:development) },
  driver_options:
)
DB.extension :pg_json
