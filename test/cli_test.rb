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

  private

  def run_cli(*argv, chdir: Dir.pwd)
    out = StringIO.new
    err = StringIO.new
    status = Dir.chdir(chdir) { Bare::CLI.new(out:, err:).run(argv) }
    [status, out.string, err.string]
  end
end
