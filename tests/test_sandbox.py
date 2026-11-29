import json
import subprocess
from pathlib import Path

import pytest

from bare_web_py.errors import ToolError
from bare_web_py.runner import PRESETS
from bare_web_py.sandbox import PROJECT, Sandbox
from bare_web_py.telemetry import CODEX_SESSION_METADATA, agent_metrics
from bare_web_py.workspace import write_scope


@pytest.mark.parametrize(
    ("role", "agent", "scopes"),
    [
        ("coder", "codex", ("app/features/posts", "tests/features/posts")),
        ("coder", "claude", ("app/features/posts", "tests/features/posts")),
        ("auditor", "copilot", ()),
    ],
)
def test_sandbox_publishes_only_the_role_output(tmp_path, monkeypatch, role, agent, scopes):
    workspace = tmp_path / "project"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text("project metadata")
    (workspace / "uv.lock").write_text("lockfile")
    (workspace / ".env").write_text("local settings")
    (workspace / "app").mkdir()
    (workspace / "app/main.py").write_text("shared bootstrap")
    calls = []
    outputs = {}
    thread_id = "01a222a9-5e3b-7063-89ad-9448a0923ae2"

    def run(args, **kwargs):
        calls.append(args[0])
        if args[0] == "create":
            assert agent in args
            readonly = next(value for value in args if value.endswith(f":{PROJECT}:ro"))
            source = Path(readonly.split(":", maxsplit=1)[0])
            assert not (source / ".env").exists()
            assert (source / "uv.lock").read_text() == "lockfile"
            assert (source / "app/main.py").read_text() == "shared bootstrap"
            writable = {f"{PROJECT}/.bare"}
            writable.update(f"{PROJECT}/{scope}" for scope in scopes)
            for value in args:
                if f":{PROJECT}/" in value:
                    origin, target = value.split(":", maxsplit=1)
                    outputs[target] = Path(origin)
            assert set(outputs) == writable
        elif args[0] == "exec" and agent in args:
            permission = {"codex": "danger-full-access", "claude": "bypassPermissions", "copilot": "--allow-all-tools"}
            assert permission[agent] in args
            assert "POSTGRES_PASSWORD" not in kwargs["env"]
            assert kwargs["env"]["UV_NO_SYNC"] == "1"
            (outputs[f"{PROJECT}/.bare"] / "result.json").write_text('{"status": "done"}')
            for scope in scopes:
                (outputs[f"{PROJECT}/{scope}"] / "edited.py").write_text("role output")
            if agent == "codex":
                event = json.dumps({"type": "thread.started", "thread_id": thread_id})
                return subprocess.CompletedProcess(args, 0, event + "\n", "")
        elif args[0] == "exec" and CODEX_SESSION_METADATA in args:
            assert args[-1] == thread_id
            event = json.dumps({"type": CODEX_SESSION_METADATA, "model": "gpt-6.2-sol", "reasoning_effort": "medium"})
            return subprocess.CompletedProcess(args, 0, event + "\n", "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(Sandbox, "_run", staticmethod(run))
    args = {
        "codex": ["codex", "exec", "--sandbox", "workspace-write", "prompt"],
        "claude": ["claude", "-p", "prompt", "--permission-mode", "acceptEdits"],
        "copilot": ["copilot", "-p", "prompt"],
    }[agent]
    result = Sandbox(None).agent(
        args, workspace, write_scope(role, "features/posts"), module="features/posts", input=None, timeout=30
    )

    assert calls == ["create"] + ["exec"] * (4 if agent == "codex" else 3) + ["rm"]
    if agent == "codex":
        assert agent_metrics(agent, result.stdout, result.stderr) == {
            "model": "gpt-6.2-sol",
            "reasoning_effort": "medium",
        }
    assert (workspace / ".bare/result.json").is_file()
    for scope in scopes:
        assert (workspace / scope / "edited.py").is_file()


def test_sandbox_cleans_up_and_discards_changes_when_mount_check_fails(tmp_path, monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args[0])
        return subprocess.CompletedProcess(args, int(args[0] == "exec"), "", "mount blocked")

    monkeypatch.setattr(Sandbox, "_run", staticmethod(run))
    with pytest.raises(ToolError, match="sbx exec failed: mount blocked"):
        Sandbox(None).agent(["claude"], tmp_path, (), module="features/posts", input=None, timeout=30)

    assert calls == ["create", "exec", "rm"]
    assert not (tmp_path / ".bare").exists()


@pytest.mark.parametrize(
    ("agent", "message", "instruction"),
    [
        ("claude", "Not logged in · Please run /login", "sbx run claude"),
        ("codex", "401 Unauthorized: Missing bearer or basic authentication", "sbx secret set openai --oauth"),
        ("copilot", "GitHub returned: Bad credentials", "sbx secret set github --command 'gh auth token'"),
    ],
)
def test_sandbox_reports_provider_login_failure(tmp_path, monkeypatch, agent, message, instruction):
    calls = []

    def run(args, **kwargs):
        calls.append(args[0])
        if args[0] == "exec" and agent in args:
            return subprocess.CompletedProcess(args, 1, "", message)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(Sandbox, "_run", staticmethod(run))
    with pytest.raises(ToolError, match="authentication required") as error:
        Sandbox(None).agent(PRESETS[agent], tmp_path, (), module="features/posts", input=None, timeout=30)

    assert instruction in str(error.value)
    assert "rerun `bare-web-py implement`" in str(error.value)
    assert calls == ["create", "exec", "exec", "exec", "rm"]


def test_sandbox_reports_docker_login_failure(monkeypatch):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "error: not signed in to Docker")

    monkeypatch.setattr(Sandbox, "_run", staticmethod(run))
    with pytest.raises(ToolError, match="Run `sbx login`"):
        Sandbox.check_available()
