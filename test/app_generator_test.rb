# frozen_string_literal: true

require "test_helper"

class AppGeneratorTest < Minitest::Test
  def test_copies_every_template_file_including_dotfiles
    in_tmpdir do |dir|
      generate(dir)

      generated = Dir.glob("**/*", File::FNM_DOTMATCH, base: dir).select { File.file?(File.join(dir, it)) }.sort
      assert_equal Bare::AppGenerator.template_files, generated
      assert_includes generated, ".gitignore"
      assert_includes generated, "migrate/.keep"
    end
  end

  def test_sets_app_name
    in_tmpdir do |dir|
      generate(dir, name: "acme-shop")

      assert_includes File.read(File.join(dir, "app_config.rb")), %(NAME = "acme-shop")
    end
  end

  def test_gemfile_uses_released_gem_by_default
    in_tmpdir do |dir|
      generate(dir)

      assert_includes File.read(File.join(dir, "Gemfile")), %(gem "bare-rb", require: false)
    end
  end

  def test_gemfile_can_point_at_local_checkout
    in_tmpdir do |dir|
      generate(dir, bare_path: "../bare-rb")

      assert_includes File.read(File.join(dir, "Gemfile")), %(gem "bare-rb", path: "../bare-rb", require: false)
    end
  end

  def test_rejects_invalid_names
    in_tmpdir do |dir|
      ["", "Acme", "1app", "my app", "../evil"].each do |name|
        assert_raises(Bare::AppGenerator::Error, name) { generate(dir, name:) }
      end
    end
  end

  def test_refuses_non_empty_destination
    in_tmpdir do |dir|
      Dir.mkdir(dir)
      File.write(File.join(dir, "keep.txt"), "mine")

      assert_raises(Bare::AppGenerator::Error) { generate(dir) }
      assert_equal ["keep.txt"], Dir.children(dir)
    end
  end

  private

  def in_tmpdir(&)
    Dir.mktmpdir do |tmp|
      yield File.join(tmp, "app")
    end
  end

  def generate(dir, name: "my_app", bare_path: nil)
    Bare::AppGenerator.new(name:, destination: dir, bare_path:).generate
  end
end
