"""The checks run every step, report every failure and never write to the process's own stdout."""

import io
import sys

from conftest import FakeOpenSpec

from bare import checker
from bare import graph as graphs


def test_runs_every_step_of_a_module(project):
    calls = []
    out = io.StringIO()
    graph = graphs.load(project / "openspec" / "architecture.json")

    def runner(command, cwd, env):
        calls.append(command)
        return 1 if "vulture" in command else 0

    result = checker.run(
        project, graph, "features/home", specs=FakeOpenSpec(project).specs(), out=out, runner=runner, env={"A": "1"}
    )

    assert not result.passed
    assert result.failed == ["vulture"]
    assert [command[2] if command[0] == "uv" else command[3] for command in calls] == [
        "ruff",
        "pyright",
        "pytest",
        "pytest",
        "vulture",
        "bandit",
        "semgrep",
    ]
    assert "--cov=app/features/home" in calls[2]
    assert "--cov-fail-under=100" in calls[2]
    assert "Failed: vulture" in out.getvalue()


def test_the_whole_project_adds_the_dependency_audit(project):
    calls = []
    graph = graphs.load(project / "openspec" / "architecture.json")

    result = checker.run(project, graph, None, specs=None, out=io.StringIO(), runner=lambda c, *_: calls.append(c) or 0)

    assert result.passed
    assert calls[-1] == ["uv", "audit", "--preview-features", "audit-command"]
    assert ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"] in calls


def test_architecture_problems_fail_the_check(project):
    (project / "app" / "features" / "home" / "services").mkdir()
    (project / "app" / "features" / "home" / "services" / "extra.py").write_text(
        "from app.config import get_settings\n"
    )
    graph = graphs.load(project / "openspec" / "architecture.json")

    result = checker.run(project, graph, "features/home", specs=None, out=io.StringIO(), runner=lambda *_: 0)

    assert result.failed == ["architecture and traceability"]
    assert result.problems == [
        "app/features/home/services/extra.py:1: features/home may not import app.config: "
        "modules never import bootstrap code"
    ]


def test_default_runner_captures_stdout_and_stderr(tmp_path, capfd):
    out = io.StringIO()
    code = "import sys; print('to stdout'); print('to stderr', file=sys.stderr); sys.exit(3)"

    assert checker.run_command([sys.executable, "-c", code], tmp_path, None, out=out) == 3

    assert "to stdout" in out.getvalue()
    assert "to stderr" in out.getvalue()
    assert capfd.readouterr() == ("", "")


def test_default_runner_reports_a_missing_command(tmp_path):
    assert checker.run_command(["definitely-not-a-command"], tmp_path, None, out=io.StringIO()) == 127
