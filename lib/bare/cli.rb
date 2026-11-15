# frozen_string_literal: true

require "optparse"
require_relative "version"
require_relative "app_generator"
require_relative "feature_installer"

module Bare
  class CLI
    USAGE = <<~TEXT
      Usage: bare <command> [options]

      Commands:
        new <app_name> [--bare-path PATH]   Scaffold a new bare-rb application
        add <feature>                       Install a feature into the app in the current directory
        extend <feature> <extension>        Add an extension to a feature installed in the current app
        list                                List features and their extensions
        version                             Print the bare-rb version
        help                                Show this message
    TEXT

    def initialize(out: $stdout, err: $stderr, features_dir: FeatureInstaller::TEMPLATES_DIR)
      @out = out
      @err = err
      @features_dir = features_dir
    end

    # Returns the process exit status.
    def run(argv)
      command, *args = argv

      case command
      when "new" then new_app(args)
      when "add" then add_feature(args)
      when "extend" then extend_feature(args)
      when "list" then list
      when "version", "--version", "-v"
        @out.puts VERSION
        0
      when nil, "help", "--help", "-h"
        @out.puts USAGE
        0
      else
        @err.puts "Unknown command: #{command}", "", USAGE
        1
      end
    end

    private

    def new_app(args)
      bare_path = nil
      parser = OptionParser.new do |opts|
        opts.on("--bare-path PATH", "Use a local bare-rb checkout in the generated Gemfile") { bare_path = it }
      end
      name, *extra = parser.parse(args)
      raise OptionParser::InvalidArgument, "expected exactly one app name" if name.nil? || extra.any?

      AppGenerator.new(name:, destination: File.expand_path(name), bare_path:).generate
      @out.puts <<~TEXT
        Created #{name}/

        Next steps:
          cd #{name}
          bundle install
          bundle exec rake db:create db:migrate tailwind:build
          bundle exec rake server
      TEXT
      0
    rescue OptionParser::ParseError, AppGenerator::Error => e
      @err.puts "bare new: #{e.message}"
      1
    end

    def add_feature(args)
      unless args.size == 1
        available = FeatureInstaller.available(templates_dir: @features_dir)
        @err.puts "Usage: bare add <feature>", "Available features: #{available.empty? ? "none yet" : available.join(", ")}"
        return 1
      end

      install("add", name: args.first)
    end

    def extend_feature(args)
      unless args.size == 2
        @err.puts "Usage: bare extend <feature> <extension>", ""
        list(@err)
        return 1
      end

      name, extension = args
      install("extend", name:, extension:) do |created|
        notes = "features/#{name}/extensions/#{extension}.rb"
        @out.puts "  read the setup notes at the top of #{notes}" if created.include?(notes)
      end
    end

    def install(command, **)
      installer = FeatureInstaller.new(**, app_root: Dir.pwd, templates_dir: @features_dir)
      created = installer.install
      created.each { @out.puts "create #{it}" }
      @out.puts "", "Next steps:"
      yield created if block_given?
      @out.puts "  bundle exec rake db:migrate test"
      0
    rescue FeatureInstaller::Error => e
      @err.puts "bare #{command}: #{e.message}"
      1
    end

    # Marks what is installed in the current directory.
    def list(io = @out)
      io.puts "Features (bare add <feature>) and their extensions (bare extend <feature> <extension>):"
      FeatureInstaller.available(templates_dir: @features_dir).each do |name|
        io.puts "  #{name}#{installed_mark(name:)}"
        FeatureInstaller.extensions(name, templates_dir: @features_dir).each do |extension|
          io.puts "    #{extension}#{installed_mark(name:, extension:)}"
        end
      end
      0
    end

    def installed_mark(**)
      installer = FeatureInstaller.new(**, app_root: Dir.pwd, templates_dir: @features_dir)
      installer.installed? ? " [installed]" : ""
    end
  end
end
