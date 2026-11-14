# frozen_string_literal: true

require "test_helper"

class FeatureInstallerTest < Minitest::Test
  FIXTURES_DIR = File.expand_path("fixtures/features", __dir__)
  TIME = Time.utc(2026, 1, 2, 3, 4, 5)

  def test_available_lists_feature_directories
    assert_equal ["demo"], Bare::FeatureInstaller.available(templates_dir: FIXTURES_DIR)
  end

  def test_copies_files_and_timestamps_migrations
    in_app do |app|
      created = install(app)

      assert_equal %w[
        features/demo/app.rb
        routes/demo.rb
        test/web/demo_test.rb
        migrate/20260102030405_create_demo_items.rb
        migrate/20260102030406_create_demo_tags.rb
      ], created
      assert_equal File.read(File.join(FIXTURES_DIR, "demo/routes/demo.rb")), File.read(File.join(app, "routes/demo.rb"))
      created.each { assert File.file?(File.join(app, it)), it }
    end
  end

  def test_refuses_existing_file_without_writing_anything
    in_app do |app|
      write(app, "routes/demo.rb", "# mine")

      error = assert_raises(Bare::FeatureInstaller::Error) { install(app) }

      assert_includes error.message, "routes/demo.rb"
      assert_equal "# mine", File.read(File.join(app, "routes/demo.rb"))
      refute Dir.exist?(File.join(app, "features/demo"))
      assert_empty Dir.children(File.join(app, "migrate"))
    end
  end

  def test_refuses_existing_feature_directory
    in_app do |app|
      FileUtils.mkdir_p(File.join(app, "features/demo"))

      error = assert_raises(Bare::FeatureInstaller::Error) { install(app) }
      assert_includes error.message, "features/demo/"
    end
  end

  def test_refuses_migration_installed_earlier
    in_app do |app|
      write(app, "migrate/20250101000000_create_demo_tags.rb", "")

      error = assert_raises(Bare::FeatureInstaller::Error) { install(app) }
      assert_includes error.message, "migrate/20250101000000_create_demo_tags.rb"
    end
  end

  def test_refuses_second_install
    in_app do |app|
      install(app)
      assert_raises(Bare::FeatureInstaller::Error) { install(app, time: TIME + 3600) }
    end
  end

  def test_unknown_feature
    in_app do |app|
      error = assert_raises(Bare::FeatureInstaller::Error) { install(app, name: "../demo") }
      assert_includes error.message, "available: demo"
    end
  end

  def test_requires_bare_app
    Dir.mktmpdir do |dir|
      error = assert_raises(Bare::FeatureInstaller::Error) { install(dir) }
      assert_includes error.message, "not a bare-rb app"
    end
  end

  private

  def in_app
    Dir.mktmpdir do |app|
      write(app, "app.rb", "")
      FileUtils.mkdir_p(File.join(app, "migrate"))
      yield app
    end
  end

  def install(app, name: "demo", time: TIME)
    Bare::FeatureInstaller.new(name:, app_root: app, time:, templates_dir: FIXTURES_DIR).install
  end

  def write(app, relative, content)
    path = File.join(app, relative)
    FileUtils.mkdir_p(File.dirname(path))
    File.write(path, content)
  end
end
