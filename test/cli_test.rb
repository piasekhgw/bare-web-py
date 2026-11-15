# frozen_string_literal: true

require "test_helper"
require "stringio"

class CLITest < Minitest::Test
  def test_new_scaffolds_app_in_current_directory
    Dir.mktmpdir do |tmp|
      status, out, = run_cli("new", "acme", chdir: tmp)

      assert_equal 0, status
      assert_includes out, "cd acme"
      assert File.file?(File.join(tmp, "acme/app_config.rb"))
    end
  end

  def test_new_reports_errors
    Dir.mktmpdir do |tmp|
      assert_equal 1, run_cli("new", chdir: tmp).first
      assert_equal 1, run_cli("new", "a", "b", chdir: tmp).first

      status, _, err = run_cli("new", "Bad", chdir: tmp)
      assert_equal 1, status
      assert_includes err, "Invalid app name"
    end
  end

  def test_version_and_help
    assert_equal [0, "#{Bare::VERSION}\n", ""], run_cli("version")
    assert_includes run_cli("help")[1], "Usage: bare"
  end

  def test_unknown_command
    status, _, err = run_cli("nope")

    assert_equal 1, status
    assert_includes err, "Unknown command: nope"
  end

  def test_add_installs_feature_into_current_app
    Dir.mktmpdir do |tmp|
      run_cli("new", "acme", chdir: tmp)
      app = File.join(tmp, "acme")

      status, out, = run_cli("add", "demo", chdir: app)

      assert_equal 0, status
      assert_includes out, "create features/demo/app.rb"
      assert_match %r{create migrate/\d{14}_create_demo_items\.rb}, out
      assert_includes out, "bundle exec rake db:migrate test"
      assert File.file?(File.join(app, "routes/demo.rb"))
    end
  end

  def test_add_lists_features_and_reports_errors
    Dir.mktmpdir do |tmp|
      status, _, err = run_cli("add", chdir: tmp)
      assert_equal 1, status
      assert_includes err, "Available features: demo"

      status, _, err = run_cli("add", "nope", chdir: tmp)
      assert_equal 1, status
      assert_includes err, "bare add: Unknown feature \"nope\""

      status, _, err = run_cli("add", "demo", chdir: tmp)
      assert_equal 1, status
      assert_includes err, "not a bare-rb app"
    end
  end

  def test_extend_installs_extension_and_list_marks_it
    Dir.mktmpdir do |tmp|
      run_cli("new", "acme", chdir: tmp)
      app = File.join(tmp, "acme")
      assert_equal "Features (bare add <feature>) and their extensions (bare extend <feature> <extension>):\n" \
                   "  demo\n    extra\n", run_cli("list", chdir: app)[1]
      run_cli("add", "demo", chdir: app)

      status, out, = run_cli("extend", "demo", "extra", chdir: app)

      assert_equal 0, status
      assert_includes out, "create features/demo/extensions/extra.rb"
      assert_includes out, "read the setup notes at the top of features/demo/extensions/extra.rb"
      assert_includes out, "bundle exec rake db:migrate test"
      assert_includes run_cli("list", chdir: app)[1], "  demo [installed]\n    extra [installed]\n"
    end
  end

  def test_extend_reports_errors
    Dir.mktmpdir do |tmp|
      run_cli("new", "acme", chdir: tmp)
      app = File.join(tmp, "acme")

      status, _, err = run_cli("extend", "demo", chdir: app)
      assert_equal 1, status
      assert_includes err, "Usage: bare extend <feature> <extension>"
      assert_includes err, "    extra"

      status, _, err = run_cli("extend", "demo", "extra", chdir: app)
      assert_equal 1, status
      assert_includes err, "bare extend: demo is not installed"
    end
  end

  private

  def run_cli(*argv, chdir: Dir.pwd)
    out = StringIO.new
    err = StringIO.new
    features_dir = File.expand_path("fixtures/features", __dir__)
    status = Dir.chdir(chdir) { Bare::CLI.new(out:, err:, features_dir:).run(argv) }
    [status, out.string, err.string]
  end
end
