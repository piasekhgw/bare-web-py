# frozen_string_literal: true

require_relative "db"

# Sequel::Model classes, one file per model in models/. Requiring this file
# gives a console without the web app: `bundle exec irb -r ./models`.
Dir[File.join(__dir__, "models", "*.rb")].sort.each { require it }
