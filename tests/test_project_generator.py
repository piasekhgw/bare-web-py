from pathlib import Path

import pytest

from bare_web_py.project_generator import Error, ProjectGenerator, template_files


def generate(destination: Path, *, name="my_project", bare_path=None) -> None:
    ProjectGenerator(name=name, destination=destination, bare_path=bare_path).generate()


def test_copies_every_template_file_including_dotfiles(tmp_path):
    destination = tmp_path / "project"
    generate(destination)

    generated = sorted(path.relative_to(destination).as_posix() for path in destination.rglob("*") if path.is_file())
    assert generated == template_files()
    assert ".gitignore" in generated
    assert ".python-version" in generated
    assert "app/capabilities/database/migrations/versions/20200101000000_create_set_updated_at_function.py" in generated
    assert "app/dependencies.json" in generated
    assert "openspec/changes/archive/.gitkeep" in generated
    assert not [path for path in generated if "__pycache__" in path or path.endswith(".pyc")]


def test_sets_project_name(tmp_path):
    generate(tmp_path / "project", name="acme-shop")

    root = tmp_path / "project"
    assert 'NAME = "acme-shop"' in (root / "app" / "capabilities" / "database" / "config.py").read_text()
    assert 'APP_NAME = "acme-shop"' in (root / "app" / "capabilities" / "ui" / "layout.py").read_text()
    assert 'name = "acme-shop"' in (root / "pyproject.toml").read_text()


def test_sets_the_runners(tmp_path):
    ProjectGenerator(name="acme", destination=tmp_path / "p", runner="codex", auditor="claude").generate()
    ProjectGenerator(name="acme", destination=tmp_path / "q", runner="copilot").generate()

    assert 'runner = "codex"\nauditor = "claude"\n' in (tmp_path / "p" / "pyproject.toml").read_text()
    assert 'runner = "copilot"\nauditor = "copilot"\n' in (tmp_path / "q" / "pyproject.toml").read_text()


def test_pyproject_uses_released_package_by_default(tmp_path):
    generate(tmp_path / "project")

    pyproject = (tmp_path / "project" / "pyproject.toml").read_text()
    assert '"bare-web-py' in pyproject
    assert "[tool.uv.sources]" not in pyproject


def test_pyproject_can_point_at_local_checkout(tmp_path):
    generate(tmp_path / "project", bare_path="../bare-web-py")

    pyproject = (tmp_path / "project" / "pyproject.toml").read_text()
    assert '[tool.uv.sources]\nbare-py = { path = "../bare-web-py", editable = true }\n\n[tool.uv]\n' in pyproject


@pytest.mark.parametrize("name", ["", "Acme", "1app", "my app", "../evil", "app\n"])
def test_rejects_invalid_names(tmp_path, name):
    with pytest.raises(Error):
        generate(tmp_path / "project", name=name)
    assert not (tmp_path / "project").exists()


def test_refuses_non_empty_destination(tmp_path):
    destination = tmp_path / "project"
    destination.mkdir()
    (destination / "keep.txt").write_text("mine")

    with pytest.raises(Error, match="not empty"):
        generate(destination)
    assert [path.name for path in destination.iterdir()] == ["keep.txt"]


def test_accepts_a_directory_with_only_a_git_repository(tmp_path):
    destination = tmp_path / "project"
    (destination / ".git").mkdir(parents=True)

    generate(destination)

    assert (destination / "app" / "main.py").is_file()
