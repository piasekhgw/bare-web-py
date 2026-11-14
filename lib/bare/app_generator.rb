# frozen_string_literal: true

require "fileutils"

module Bare
  # Copies lib/bare/templates/app into a new directory. Files are copied
  # verbatim; the only substitutions are the explicit ones in #render.
  class AppGenerator
    class Error < StandardError; end

    TEMPLATE_DIR = File.expand_path("templates/app", __dir__)
    NAME_FORMAT = /\A[a-z][a-z0-9_-]*\z/

    # Relative paths of every template file, including dotfiles.
    def self.template_files
      Dir.glob("**/*", File::FNM_DOTMATCH, base: TEMPLATE_DIR)
        .select { File.file?(File.join(TEMPLATE_DIR, it)) }
        .sort
    end

    # bare_path: point the generated Gemfile at a local bare-rb checkout
    # (used by sample_app/, which lives inside this repository).
    def initialize(name:, destination:, bare_path: nil)
      @name = name
      @destination = destination
      @bare_path = bare_path
    end

    def generate
      unless NAME_FORMAT.match?(@name)
        raise Error, "Invalid app name #{@name.inspect}: use lowercase letters, digits, '_' or '-', starting with a letter"
      end
      if Dir.exist?(@destination) && !Dir.empty?(@destination)
        raise Error, "#{@destination} already exists and is not empty"
      end

      self.class.template_files.each do |relative|
        target = File.join(@destination, relative)
        FileUtils.mkdir_p(File.dirname(target))
        File.write(target, render(relative, File.read(File.join(TEMPLATE_DIR, relative))))
      end
    end

    private

    def render(relative, content)
      case relative
      when "app_config.rb"
        substitute(relative, content, /^  NAME = ".*"$/, %(  NAME = "#{@name}"))
      when "Gemfile"
        return content unless @bare_path

        substitute(relative, content, 'gem "bare-rb", require: false',
          %(gem "bare-rb", path: #{@bare_path.dump}, require: false))
      else
        content
      end
    end

    # Fails loudly if a template no longer contains the expected line.
    def substitute(relative, content, pattern, replacement)
      raise Error, "Template #{relative} no longer matches #{pattern.inspect}" unless content.match?(pattern)

      content.sub(pattern) { replacement }
    end
  end
end
