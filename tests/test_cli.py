import io
from importlib.metadata import version
from pathlib import Path

import pytest

from bare.cli import CLI

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "modules"


def run_cli(*argv: str, cwd: Path | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    status = CLI(out=out, err=err, cwd=cwd, modules_dir=FIXTURES_DIR).run(list(argv))
    return status, out.getvalue(), err.getvalue()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    assert run_cli("new", "acme", cwd=tmp_path)[0] == 0
    return tmp_path / "acme"


def test_new_scaffolds_app_in_current_directory(tmp_path):
    status, out, _ = run_cli("new", "acme", cwd=tmp_path)

    assert status == 0
    assert "cd acme" in out
    assert "createdb acme_development" in out
    assert "uv run fastapi dev" in out
    assert (tmp_path / "acme" / "app" / "config.py").is_file()


def test_new_with_bare_path(tmp_path):
    status, _, _ = run_cli("new", "--bare-path=../bare-py", "acme", cwd=tmp_path)

    assert status == 0
    assert 'path = "../bare-py"' in (tmp_path / "acme" / "pyproject.toml").read_text()


def test_new_reports_errors(tmp_path):
    assert run_cli("new", cwd=tmp_path)[0] == 1
    assert run_cli("new", "a", "b", cwd=tmp_path)[0] == 1
    assert "invalid option: --nope" in run_cli("new", "a", "--nope", cwd=tmp_path)[2]

    status, _, err = run_cli("new", "Bad", cwd=tmp_path)
    assert status == 1
    assert "bare new: Invalid project name" in err


def test_version_and_help():
    assert run_cli("version") == (0, f"{version('bare-py')}\n", "")
    assert "Usage: bare" in run_cli("help")[1]
    assert "Usage: bare" in run_cli()[1]


def test_unknown_command():
    status, _, err = run_cli("nope")

    assert status == 1
    assert "Unknown command: nope" in err


def test_add_installs_module_and_list_marks_it(project):
    assert run_cli("list", cwd=project)[1] == "Available modules (bare add <module>):\n  demo\n"

    status, out, _ = run_cli("add", "demo", "--owner", "accounts", cwd=project)

    assert status == 0
    assert "create app/demo/router.py" in out
    assert "uv run alembic upgrade head" in out
    assert "  demo [installed]\n" in run_cli("list", cwd=project)[1]


def test_add_reports_errors(project):
    status, _, err = run_cli("add", cwd=project)
    assert status == 1
    assert "Available modules: demo" in err

    status, _, err = run_cli("add", "demo", cwd=project)
    assert status == 1
    assert "bare add: demo belongs to an owner" in err
