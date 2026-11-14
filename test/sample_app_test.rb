# frozen_string_literal: true

require "test_helper"

# sample_app/ is committed so it can be browsed and run, but its source of
# truth is lib/bare/templates/app. This test fails when the two drift apart.
class SampleAppTest < Minitest::Test
  SAMPLE_APP_DIR = File.expand_path("../sample_app", __dir__)
  # Files produced locally by bundle/tailwind/editors, not by `bare new`.
  LOCAL_FILES = %r{\A(Gemfile\.lock\z|\.bundle/|\.ruby-lsp/|public/assets/)}
  HINT = "sample_app/ differs from lib/bare/templates/app: port your change to the template, " \
         "then run `bundle exec rake sample_app:generate`"

  def test_sample_app_matches_templates
    Dir.mktmpdir do |tmp|
      generated = File.join(tmp, "sample_app")
      Bare::AppGenerator.new(name: "sample_app", destination: generated, bare_path: "..").generate

      expected = snapshot(generated)
      actual = snapshot(SAMPLE_APP_DIR).reject { |path, _| path.match?(LOCAL_FILES) }

      assert_equal expected.keys, actual.keys, HINT
      expected.each { |path, content| assert_equal content, actual[path], "#{path}: #{HINT}" }
    end
  end

  private

  def snapshot(dir)
    Dir.glob("**/*", File::FNM_DOTMATCH, base: dir)
      .select { File.file?(File.join(dir, it)) }
      .sort
      .to_h { [it, File.read(File.join(dir, it))] }
  end
end
