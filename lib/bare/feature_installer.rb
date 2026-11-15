# frozen_string_literal: true

require "fileutils"

module Bare
  # Copies lib/bare/templates/features/<name> (`bare add`) or one of its
  # extensions, lib/bare/templates/features/<name>/extensions/<extension>
  # (`bare extend`), into an existing bare-rb app. A template mirrors the app
  # layout (features/<name>/, migrate/, routes/, test/), so files land under the
  # same relative paths; a feature's top-level extensions/ is never copied by
  # `bare add`. The only change: migrations in migrate/ get a UTC timestamp
  # prefix. Never overwrites anything: on any conflict nothing is written.
  class FeatureInstaller
    class Error < StandardError; end

    TEMPLATES_DIR = File.expand_path("templates/features", __dir__)
    EXTENSIONS_DIR = "extensions"
    MIGRATIONS_DIR = "migrate"

    def self.available(templates_dir: TEMPLATES_DIR)
      subdirectories(templates_dir)
    end

    def self.extensions(name, templates_dir: TEMPLATES_DIR)
      subdirectories(File.join(templates_dir, name, EXTENSIONS_DIR))
    end

    def self.subdirectories(dir)
      return [] unless Dir.exist?(dir)

      Dir.children(dir).select { File.directory?(File.join(dir, it)) }.sort
    end
    private_class_method :subdirectories

    # extension: install this extension of the (already installed) feature `name`.
    # time: timestamp of the first migration; each next one is a second later.
    def initialize(name:, app_root:, extension: nil, time: Time.now.utc, templates_dir: TEMPLATES_DIR)
      @name = name
      @extension = extension
      @app_root = app_root
      @time = time.utc
      @templates_dir = templates_dir
    end

    # True when `install` would refuse because some of its files already exist.
    def installed?
      conflicts(build_plan).any?
    end

    # Returns the created paths, relative to app_root.
    def install
      validate!
      plan = build_plan

      conflicts = conflicts(plan)
      if conflicts.any?
        raise Error, "Cannot install #{label}; these already exist:\n  #{conflicts.join("\n  ")}"
      end

      plan.each do |source, target|
        path = File.join(@app_root, target)
        FileUtils.mkdir_p(File.dirname(path))
        FileUtils.cp(source, path)
      end
      plan.map(&:last)
    end

    private

    def label
      @extension ? "#{@name} #{@extension}" : @name
    end

    def source_dir
      feature_dir = File.join(@templates_dir, @name)
      @extension ? File.join(feature_dir, EXTENSIONS_DIR, @extension) : feature_dir
    end

    def validate!
      available = self.class.available(templates_dir: @templates_dir)
      raise Error, "Unknown feature #{@name.inspect} (available: #{list(available)})" unless available.include?(@name)
      if @extension
        available = self.class.extensions(@name, templates_dir: @templates_dir)
        raise Error, "Unknown extension #{label.inspect} (available: #{list(available)})" unless available.include?(@extension)
      end
      unless File.file?(File.join(@app_root, "app.rb")) && Dir.exist?(File.join(@app_root, MIGRATIONS_DIR))
        raise Error, "#{@app_root} is not a bare-rb app (no app.rb or migrate/); run this inside your app"
      end
      return if @extension.nil? || Dir.exist?(File.join(@app_root, "features", @name))

      raise Error, "#{@name} is not installed (no features/#{@name}/); run `bare add #{@name}` first"
    end

    def list(names)
      names.empty? ? "none yet" : names.join(", ")
    end

    # [[absolute source, target relative to app_root], ...]
    def build_plan
      files = Dir.glob("**/*", File::FNM_DOTMATCH, base: source_dir)
        .select { File.file?(File.join(source_dir, it)) }
        .reject { it.start_with?("#{EXTENSIONS_DIR}/") }
        .sort
      migrations, others = files.partition { File.dirname(it) == MIGRATIONS_DIR }

      plan = others.map { [File.join(source_dir, it), it] }
      migrations.each_with_index do |relative, index|
        stamp = (@time + index).strftime("%Y%m%d%H%M%S")
        plan << [File.join(source_dir, relative), "#{MIGRATIONS_DIR}/#{stamp}_#{File.basename(relative)}"]
      end
      plan
    end

    def conflicts(plan)
      found = plan.map(&:last).select { File.exist?(File.join(@app_root, it)) }
      feature_dir = "features/#{@name}"
      found << "#{feature_dir}/" if @extension.nil? && Dir.exist?(File.join(@app_root, feature_dir))

      # The same migration installed earlier under another timestamp.
      plan.map(&:last).select { it.start_with?("#{MIGRATIONS_DIR}/") }.each do |target|
        description = File.basename(target).sub(/\A\d+_/, "")
        found.concat(Dir.glob("#{MIGRATIONS_DIR}/*_#{description}", base: @app_root))
      end
      found.uniq.sort
    end
  end
end
