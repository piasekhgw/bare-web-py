# frozen_string_literal: true

require_relative "../../db"

# Sequel::Model classes private to Features::Auth, one file per model.
Dir[File.join(__dir__, "models", "*.rb")].sort.each { require it }
