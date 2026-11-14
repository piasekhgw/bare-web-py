# frozen_string_literal: true

require "roda"
require_relative "models"
require_relative "views/home"
require_relative "views/not_found"

# The Host: the only Roda app that knows about features. It mounts them in
# routes/<prefix>.rb and passes them a request context in env["app.context"].
class App < Roda
  opts[:root] = __dir__

  # Serves the compiled Tailwind CSS (public/assets/app.css).
  plugin :public

  plugin :default_headers,
    "content-type" => "text/html; charset=utf-8",
    "x-content-type-options" => "nosniff",
    "x-frame-options" => "DENY",
    "referrer-policy" => "strict-origin-when-cross-origin"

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
