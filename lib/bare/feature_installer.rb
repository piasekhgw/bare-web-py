# frozen_string_literal: true

require "fileutils"

module Bare
  # Copies lib/bare/templates/features/<name> into an existing bare-rb app.
  # A feature template mirrors the app layout (features/<name>/, migrate/,
  # routes/, test/), so files land under the same relative paths. The only
  # change: migrations in migrate/ get a UTC timestamp prefix. Never
  # overwrites anything: on any conflict nothing is written.
  class FeatureInstaller
    class Error < StandardError; end

    TEMPLATES_DIR = File.expand_path("templates/features", __dir__)
    MIGRATIONS_DIR = "migrate"

    def self.available(templates_dir: TEMPLATES_DIR)
      return [] unless Dir.exist?(templates_dir)

      Dir.children(templates_dir).select { File.directory?(File.join(templates_dir, it)) }.sort
    end

    # time: timestamp of the first migration; each next one is a second later.
    def initialize(name:, app_root:, time: Time.now.utc, templates_dir: TEMPLATES_DIR)
      @name = name
      @app_root = app_root
      @time = time.utc
      @templates_dir = templates_dir
    end

    # Returns the created paths, relative to app_root.
    def install
      validate!
      plan = build_plan

      conflicts = conflicts(plan)
      if conflicts.any?
        raise Error, "Cannot install #{@name}; these already exist:\n  #{conflicts.join("\n  ")}"
      end

      plan.each do |source, target|
        path = File.join(@app_root, target)
        FileUtils.mkdir_p(File.dirname(path))
        FileUtils.cp(source, path)
      end
      plan.map(&:last)
    end

    private

    def validate!
      available = self.class.available(templates_dir: @templates_dir)
      unless available.include?(@name)
        list = available.empty? ? "none yet" : available.join(", ")
        raise Error, "Unknown feature #{@name.inspect} (available: #{list})"
      end
      return if File.file?(File.join(@app_root, "app.rb")) && Dir.exist?(File.join(@app_root, MIGRATIONS_DIR))

      raise Error, "#{@app_root} is not a bare-rb app (no app.rb or migrate/); run this inside your app"
    end

    # [[absolute source, target relative to app_root], ...]
    def build_plan
      source_dir = File.join(@templates_dir, @name)
      files = Dir.glob("**/*", File::FNM_DOTMATCH, base: source_dir)
        .select { File.file?(File.join(source_dir, it)) }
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
      found << "#{feature_dir}/" if Dir.exist?(File.join(@app_root, feature_dir))

      # The same migration installed earlier under another timestamp.
      plan.map(&:last).select { it.start_with?("#{MIGRATIONS_DIR}/") }.each do |target|
        description = File.basename(target).sub(/\A\d+_/, "")
        found.concat(Dir.glob("#{MIGRATIONS_DIR}/*_#{description}", base: @app_root))
      end
      found.uniq.sort
    end
  end
end
