# frozen_string_literal: true

require "roda"
require_relative "app_config"
require_relative "mail"
require_relative "models"
require_relative "views/home"
require_relative "views/not_found"

# The Host: the only Roda app that knows about features. It mounts them in
# routes/<prefix>.rb and passes them a request context in env["app.context"].
class App < Roda
  opts[:root] = __dir__

  SECURITY_HEADERS = {
    "x-content-type-options" => "nosniff",
    "x-frame-options" => "DENY",
    "referrer-policy" => "strict-origin-when-cross-origin"
  }.freeze

  # Serves the compiled Tailwind CSS (public/assets/app.css).
  plugin :public

  plugin :default_headers, { "content-type" => "text/html; charset=utf-8", **SECURITY_HEADERS }

  # Features mounted with r.run build their own responses, which skip
  # default_headers; add the security headers they did not set themselves.
  plugin :hooks
  after do |response|
    SECURITY_HEADERS.each { |name, value| response[1][name] ||= value } if response
  end

  # Encrypted cookie session, owned by the Host and shared with mounted
  # features through env["rack.session"] (values must round-trip via JSON).
  plugin :sessions,
    secret: AppConfig.env_var("SESSION_SECRET", development: "development-only-session-secret-" * 2)

  plugin :not_found do
    Views::NotFound.new.call
  end

  # One routing file per URL prefix, e.g. routes/auth.rb handles /auth.
  plugin :hash_branches
  Dir[File.join(__dir__, "routes", "*.rb")].sort.each { require it }

  route do |r|
    env["app.context"] = context

    r.public
    r.hash_branches

    r.root do
      Views::Home.new.call
    end
  end

  Dir[File.join(__dir__, "helpers", "*.rb")].sort.each { require it }
end
