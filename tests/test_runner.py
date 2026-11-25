import json
import subprocess
import sys
from pathlib import Path

import pytest

from bare.errors import ToolError, UsageError
from bare.graph import DependencyGraph
from bare.runner import PRESETS, CommandRunner, Task, configured, generate_graph
from bare.workspace import outside_scope, task_database_url, write_scope

AGENT = """
import json, os, pathlib, sys
prompt = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
path = pathlib.Path(".bare/result.json")
path.write_text(json.dumps({"status": "done", "prompt": prompt, "db": os.environ["TEST_DATABASE_URL"]}))
"""


def task(tmp_path):
    return Task(role="coder", module="features/a", prompt="do it", workdir=tmp_path, env={"TEST_DATABASE_URL": "x"})


def test_command_runner_passes_the_prompt_as_an_argument(tmp_path):
    result = CommandRunner([sys.executable, "-c", AGENT, "{prompt}"]).run(task(tmp_path))

    assert result.ok
    assert result.data == {"status": "done", "prompt": "do it", "db": "x"}


def test_command_runner_passes_the_prompt_on_stdin(tmp_path):
    result = CommandRunner([sys.executable, "-c", AGENT]).run(task(tmp_path))

    assert result.data["prompt"] == "do it"


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        (["definitely-not-an-agent"], "definitely-not-an-agent: command not found"),
        ([sys.executable, "-c", "import sys; sys.exit(2)"], "exit code 2"),
        ([sys.executable, "-c", "pass"], "no valid .bare/result.json"),
    ],
)
def test_command_runner_failures(tmp_path, command, reason):
    result = CommandRunner(command).run(task(tmp_path))

    assert not result.ok
    assert reason in result.data["reason"]


def test_configured_runners(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare]\nrunner = "mine"\nauditor = "codex"\ntimeout = 60\n'
        '[tool.bare.runners.mine]\ncommand = ["my-agent", "{prompt}"]\n'
    )

    runners = configured(tmp_path)

    assert runners.implementer.command == ["my-agent", "{prompt}"]
    assert runners.for_role("auditor").command == PRESETS["codex"]
    assert runners.implementer.timeout == 60


@pytest.mark.parametrize("config", ['[tool.bare]\nrunner = "unknown"\n', "[tool.bare]\ntimeout = -1\n", "[tool.bare\n"])
def test_invalid_runner_configuration(tmp_path, config):
    (tmp_path / "pyproject.toml").write_text(config)

    with pytest.raises(UsageError):
        configured(tmp_path)


def test_presets_take_the_prompt_as_an_argument():
    assert all("{prompt}" in command for command in PRESETS.values())


@pytest.mark.parametrize("designer", ["codex", "claude"])
def test_graph_designers_use_the_native_output_schema(tmp_path, monkeypatch, designer):
    (tmp_path / "pyproject.toml").write_text(f'[tool.bare]\nrunner = "copilot"\ndesigner = "{designer}"\n')
    schema = DependencyGraph.model_json_schema()
    graph = {"features": [], "capabilities": []}

    def run(command, *, cwd, input, **kwargs):
        assert command[0] == designer
        assert cwd != tmp_path
        assert input == "Graph design brief"
        if designer == "codex":
            schema_path = Path(command[command.index("--output-schema") + 1])
            assert json.loads(schema_path.read_text()) == schema
            result_path = Path(command[command.index("--output-last-message") + 1])
            result_path.write_text(json.dumps(graph))
            return subprocess.CompletedProcess(command, 0, stdout="agent progress", stderr="")
        assert json.loads(command[command.index("--json-schema") + 1]) == schema
        assert command[command.index("--output-format") + 1] == "json"
        output = json.dumps({"result": "Agent chatter", "structured_output": graph, "is_error": False})
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    assert json.loads(generate_graph(tmp_path, "Graph design brief", schema)) == graph


def test_graph_generation_reports_a_missing_structured_result(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[tool.bare]\nrunner = "claude"\n')
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, '{"result":"declined"}', "")
    )
    with pytest.raises(ToolError, match="no structured graph"):
        generate_graph(tmp_path, "Brief", DependencyGraph.model_json_schema())


def test_graph_generation_reports_an_unsupported_designer(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.bare]\nrunner = "copilot"\n')
    with pytest.raises(UsageError, match="unavailable for 'copilot'"):
        generate_graph(tmp_path, "Brief", DependencyGraph.model_json_schema())


def test_write_scopes():
    assert outside_scope(["tests/features/a/test_a.py"], write_scope("tester", "features/a")) == []
    assert outside_scope(["app/features/a/x.py", "tests/features/ab/t.py"], write_scope("tester", "features/a")) == [
        "app/features/a/x.py",
        "tests/features/ab/t.py",
    ]
    assert outside_scope(["app/features/a/../b/x.py"], write_scope("coder", "features/a")) == [
        "app/features/a/../b/x.py"
    ]
    assert outside_scope(["app/x.py"], write_scope("auditor", "features/a")) == ["app/x.py"]


def test_task_database_url():
    assert (
        task_database_url("postgresql+psycopg://u:p@db:5432/app_test?sslmode=require", "features-a")
        == "postgresql+psycopg://u:p@db:5432/app_test_features_a?sslmode=require"
    )
    long = task_database_url("postgresql+psycopg://localhost/app_test", "capabilities-" + "x" * 80)
    assert len(long.rpartition("/")[2]) == 57
