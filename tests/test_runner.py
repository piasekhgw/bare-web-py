import json
import subprocess
import sys
from pathlib import Path

import pytest

from bare_web_py.errors import ToolError, UsageError
from bare_web_py.graph import DependencyGraph
from bare_web_py.runner import PRESETS, CommandRunner, Task, configured, generate_design, generate_graph, read_result
from bare_web_py.workspace import outside_scope, task_database_url, write_scope

AGENT = """
import json, os, pathlib, sys
prompt = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
path = pathlib.Path(".bare/result.json")
path.write_text(json.dumps({"status": "done", "prompt": prompt, "db": os.environ["TEST_DATABASE_URL"]}))
"""


def task(tmp_path):
    return Task(role="coder", module="features/a", prompt="do it", workdir=tmp_path, env={"TEST_DATABASE_URL": "x"})


def test_task_result_cannot_point_to_a_host_file(tmp_path):
    agent_task = task(tmp_path / "workspace")
    agent_task.result_path.parent.mkdir(parents=True)
    private = tmp_path / "outside.json"
    private.write_text('{"status": "done"}')
    agent_task.result_path.symlink_to(private)

    assert not read_result(agent_task).ok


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
        '[tool.bare-web-py]\nrunner = "mine"\nauditor = "codex"\ntimeout = 60\n'
        '[tool.bare-web-py.runners.mine]\ncommand = ["my-agent", "{prompt}"]\n'
    )

    runners = configured(tmp_path)

    assert runners.implementer.command == ["my-agent", "{prompt}"]
    assert runners.for_role("auditor").command == PRESETS["codex"]
    assert runners.implementer.timeout == 60


@pytest.mark.parametrize(
    "config",
    ['[tool.bare-web-py]\nrunner = "unknown"\n', "[tool.bare-web-py]\ntimeout = -1\n", "[tool.bare-web-py\n"],
)
def test_invalid_runner_configuration(tmp_path, config):
    (tmp_path / "pyproject.toml").write_text(config)

    with pytest.raises(UsageError):
        configured(tmp_path)


@pytest.mark.parametrize("name", PRESETS)
def test_model_override_for_builtin_runners(tmp_path, name):
    (tmp_path / "pyproject.toml").write_text(f'[tool.bare-web-py]\nrunner = "{name}"\n')

    runners = configured(tmp_path, "test-model")

    start, flags = (["codex", "exec"], PRESETS[name][2:]) if name == "codex" else ([name], PRESETS[name][1:])
    expected = [*start, "--model", "test-model", *flags]
    assert runners.for_role("coder").command == expected
    assert runners.for_role("auditor").command == expected
    assert "--model" not in PRESETS[name]


def test_runner_override_uses_only_tools_selected_at_init(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare-web-py]\ntools = ["claude", "copilot"]\nrunner = "claude"\nauditor = "claude"\n'
    )

    runners = configured(tmp_path, "test-model", "copilot")

    assert runners.implementer.command[:3] == ["copilot", "--model", "test-model"]
    assert runners.auditor.command[:3] == ["claude", "--model", "test-model"]
    with pytest.raises(UsageError, match="agent 'codex' is not enabled"):
        configured(tmp_path, selected_runner="codex")


def test_configured_auditor_and_designer_must_be_selected_at_init(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare-web-py]\ntools = ["codex"]\nrunner = "codex"\nauditor = "claude"\n'
    )

    with pytest.raises(UsageError, match="agent 'claude' is not enabled"):
        configured(tmp_path)
    with pytest.raises(UsageError, match="agent 'claude' is not enabled"):
        generate_graph(tmp_path, "Brief", DependencyGraph.model_json_schema(), designer="claude")


def test_legacy_projects_use_the_openspec_tool_selection(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.bare-web-py]\nrunner = "copilot"\n')
    marker = tmp_path / ".agents" / "skills" / ".openspec-target"
    marker.parent.mkdir(parents=True)
    marker.write_text("claude own-files\ngithub-copilot\n")

    assert configured(tmp_path).implementer.command == PRESETS["copilot"]
    assert configured(tmp_path, selected_runner="claude").implementer.command == PRESETS["claude"]
    with pytest.raises(UsageError, match="agent 'codex' is not enabled"):
        configured(tmp_path, selected_runner="codex")


def test_shared_model_applies_to_distinct_auditor_and_can_be_overridden(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.bare-web-py]\nrunner = "copilot"\nauditor = "codex"\n')

    runners = configured(tmp_path, "test-model")

    assert runners.implementer.command[:3] == ["copilot", "--model", "test-model"]
    assert runners.auditor.command[:4] == ["codex", "exec", "--model", "test-model"]
    distinct = configured(tmp_path, "test-model", role_models={"auditor": "audit-model"})
    assert distinct.auditor.command[:4] == ["codex", "exec", "--model", "audit-model"]


def test_role_models_resolve_in_priority_order(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare-web-py]\nrunner = "claude"\nmodel = "sonnet"\ncoder_model = "haiku"\n'
    )
    defaults = configured(tmp_path)
    assert defaults.for_role("coder").command[:3] == ["claude", "--model", "haiku"]
    assert defaults.for_role("auditor").command[:3] == ["claude", "--model", "sonnet"]

    run = configured(tmp_path, "opus", role_models={"coder": "coding"})
    assert run.for_role("coder").command[:3] == ["claude", "--model", "coding"]
    assert run.for_role("auditor").command[:3] == ["claude", "--model", "opus"]


def test_copilot_complete_design_uses_the_configured_designer_model(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare-web-py]\nrunner = "copilot"\nmodel = "sonnet"\ndesigner_model = "opus"\n'
    )

    def run(command, *, input, **kwargs):
        assert command[:3] == ["copilot", "--model", "opus"]
        assert input.startswith("Design brief")
        assert '"type": "object"' in input
        return subprocess.CompletedProcess(command, 0, stdout="{}", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    assert generate_design(tmp_path, "Design brief", {"type": "object"}) == "{}"


def test_model_override_reports_custom_runner(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.bare-web-py]\nrunner = "mine"\n[tool.bare-web-py.runners.mine]\ncommand = ["my-agent", "{prompt}"]\n'
    )

    with pytest.raises(UsageError, match="unavailable for custom runner"):
        configured(tmp_path, "test-model")


def test_presets_take_the_prompt_as_an_argument():
    assert all("{prompt}" in command for command in PRESETS.values())


@pytest.mark.parametrize("designer", ["codex", "claude"])
@pytest.mark.parametrize("model", [None, "test-model"])
def test_graph_designers_use_the_native_output_schema(tmp_path, monkeypatch, designer, model):
    (tmp_path / "pyproject.toml").write_text(f'[tool.bare-web-py]\nrunner = "copilot"\ndesigner = "{designer}"\n')
    schema = DependencyGraph.model_json_schema()
    graph = {"features": [], "capabilities": []}

    def run(command, *, cwd, input, **kwargs):
        assert command[0] == designer
        if model is None:
            assert "--model" not in command
        else:
            assert command[command.index("--model") + 1] == model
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
    assert json.loads(generate_graph(tmp_path, "Graph design brief", schema, model=model)) == graph


def test_graph_generation_reports_a_missing_structured_result(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[tool.bare-web-py]\nrunner = "claude"\n')
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, '{"result":"declined"}', "")
    )
    with pytest.raises(ToolError, match="no structured graph"):
        generate_graph(tmp_path, "Brief", DependencyGraph.model_json_schema())


def test_graph_generation_reports_an_unsupported_designer(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.bare-web-py]\nrunner = "copilot"\n')
    with pytest.raises(UsageError, match="unavailable for 'copilot'"):
        generate_graph(tmp_path, "Brief", DependencyGraph.model_json_schema())


def test_write_scopes():
    assert outside_scope(["tests/features/a/test_a.py"], write_scope("coder", "features/a")) == []
    assert outside_scope(["app/features/a/x.py", "tests/features/ab/t.py"], write_scope("coder", "features/a")) == [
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


@pytest.mark.parametrize(
    ("agent", "stdout", "stderr", "model", "usage"),
    [
        (
            "codex",
            '{"type":"thread.started","thread_id":"abc"}\n'
            '{"type":"turn.completed","usage":{"input_tokens":120,"cached_input_tokens":90,'
            '"cache_write_input_tokens":0,"output_tokens":34,"reasoning_output_tokens":21}}\n',
            "model: gpt-codex\ntokens used\n64\n",
            "gpt-codex",
            {
                "input_tokens": 120,
                "cache_read_tokens": 90,
                "cache_write_tokens": 0,
                "output_tokens": 34,
                "reasoning_tokens": 21,
            },
        ),
        (
            "codex",
            "agent response",
            "model: gpt-codex\ntokens used\n12,345\n",
            "gpt-codex",
            {"reported_total_tokens": 12345},
        ),
        ("codex", '{"type":"turn.failed","error":{"message":"interrupted"}}\n', "", None, None),
        (
            "claude",
            '{"type":"result","modelUsage":{"claude-sonnet":{"inputTokens":120,"outputTokens":34,'
            '"cacheReadInputTokens":9,"thinkingTokens":4}}}',
            "",
            "claude-sonnet",
            {"input_tokens": 120, "output_tokens": 34, "cache_read_tokens": 9, "reasoning_tokens": 4},
        ),
        (
            "copilot",
            '{"type":"session.start"}\n{"type":"session.shutdown","data":{"modelMetrics":'
            '{"gpt-copilot":{"usage":{"inputTokens":11,"outputTokens":2,"cacheReadTokens":3}},'
            '"claude-sonnet":{"usage":{"inputTokens":19,"outputTokens":4,"cacheReadTokens":7}}}}}\n',
            "",
            "gpt-copilot, claude-sonnet",
            {"input_tokens": 30, "output_tokens": 6, "cache_read_tokens": 10},
        ),
    ],
)
def test_builtin_runner_reads_usage_from_native_output(tmp_path, agent, stdout, stderr, model, usage):
    def execute(command, _input, _timeout):
        assert ("--output-format" in command) == (agent != "codex")
        assert ("--json" in command) == (agent == "codex")
        (tmp_path / ".bare/result.json").write_text('{"status": "done"}')
        return subprocess.CompletedProcess(command, 0, stdout + ("x" * 4500 if agent == "codex" else ""), stderr)

    runner = CommandRunner(PRESETS[agent], sandboxed=True)
    result = runner.run(Task(role="coder", module="features/a", prompt="do it", workdir=tmp_path, execute=execute))
    assert result.ok
    assert result.metrics.get("model") == model
    assert result.metrics.get("usage") == usage
    if agent == "copilot":
        assert result.metrics["model_usage"]["gpt-copilot"]["input_tokens"] == 11
