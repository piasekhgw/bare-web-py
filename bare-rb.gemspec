# frozen_string_literal: true

require_relative "lib/bare/version"

Gem::Specification.new do |spec|
  spec.name = "bare-rb"
  spec.version = Bare::VERSION
  spec.authors = ["Wojciech Piasecki"]
  spec.summary = "Development-only CLI & MCP server that scaffolds bare-rb apps and installs features as plain Ruby files."
  spec.license = "MIT"
  spec.required_ruby_version = ">= 4.0"

  # Templates include dotfiles (.gitignore, .ruby-version, .keep), so match them explicitly.
  spec.files = Dir.glob(["lib/**/*", "exe/*"], File::FNM_DOTMATCH).select { File.file?(it) }
  spec.bindir = "exe"
  spec.executables = ["bare"]
  spec.require_paths = ["lib"]
end
