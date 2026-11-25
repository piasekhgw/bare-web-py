"""The interchangeable agent runner of `bare implement`: one fresh-context task
(tester, coder or auditor of one module) per call, in its own workspace.

An agent reports by writing JSON to .bare/result.json in its workspace.
CommandRunner runs a coding-agent CLI (presets for Claude Code, Codex and
GitHub Copilot, or any command from [tool.bare.runners.<name>]); FakeRunner
runs a Python function, for tests.
"""

import json
import os
import subprocess
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Protocol

from bare.errors import ToolError, UsageError
from bare.prompts import RESULT_FILE

ROLES = ("tester", "coder", "auditor")
DEFAULT_TIMEOUT = 3600
STRUCTURED_DESIGNERS = ("codex", "claude")
# "{prompt}" is replaced by the prompt; without it the prompt goes to stdin.
PRESETS: dict[str, list[str]] = {
    "claude": [
        *["claude", "-p", "{prompt}", "--permission-mode", "acceptEdits"],
        *["--allowedTools", "Read,Edit,Write,Glob,Grep,Bash(uv run:*),Bash(git diff:*),Bash(git status:*)"],
    ],
    "codex": ["codex", "exec", "--sandbox", "workspace-write", "{prompt}"],
    "copilot": [
        *["copilot", "-p", "{prompt}", "--allow-tool", "write"],
        *["--allow-tool", "shell(uv run)", "--allow-tool", "shell(git diff)", "--allow-tool", "shell(git status)"],
    ],
}


@dataclass(frozen=True)
class Task:
    role: str
    module: str
    prompt: str
    workdir: Path
    env: Mapping[str, str] = field(default_factory=dict[str, str])

    @property
    def result_path(self) -> Path:
        return self.workdir / RESULT_FILE


@dataclass(frozen=True)
class TaskResult:
    ok: bool
    data: dict[str, Any]
    output: str = ""

    @property
    def status(self) -> str:
        return str(self.data.get("status") or self.data.get("verdict") or "failed")


class AgentRunner(Protocol):
    def run(self, task: Task) -> TaskResult: ...


def read_result(task: Task, output: str = "") -> TaskResult:
    try:
        data = json.loads(task.result_path.read_text())
    except (OSError, ValueError) as error:
        return TaskResult(
            ok=False, data={"status": "failed", "reason": f"no valid {RESULT_FILE}: {error}"}, output=output
        )
    if not isinstance(data, dict):
        return TaskResult(
            ok=False, data={"status": "failed", "reason": f"{RESULT_FILE} is not an object"}, output=output
        )
    return TaskResult(ok=True, data=data, output=output)  # pyright: ignore[reportUnknownArgumentType]


def _prepare(task: Task) -> None:
    task.result_path.parent.mkdir(parents=True, exist_ok=True)
    task.result_path.unlink(missing_ok=True)


@dataclass
class CommandRunner:
    command: list[str]
    timeout: int = DEFAULT_TIMEOUT

    def run(self, task: Task) -> TaskResult:
        _prepare(task)
        uses_argument = any("{prompt}" in part for part in self.command)
        command = [part.replace("{prompt}", task.prompt) for part in self.command]
        try:
            completed = subprocess.run(
                command,
                cwd=task.workdir,
                env={**os.environ, **task.env},
                input=None if uses_argument else task.prompt,
                stdin=subprocess.DEVNULL if uses_argument else None,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError:
            return TaskResult(ok=False, data={"status": "failed", "reason": f"{command[0]}: command not found"})
        except subprocess.TimeoutExpired:
            return TaskResult(ok=False, data={"status": "failed", "reason": f"timed out after {self.timeout}s"})
        output = (completed.stdout + completed.stderr)[-4000:]
        if completed.returncode != 0:
            return TaskResult(
                ok=False, data={"status": "failed", "reason": f"exit code {completed.returncode}"}, output=output
            )
        return read_result(task, output)


@dataclass
class FakeRunner:
    """Runs `handler(task)` in place of an agent; it may write files in
    task.workdir and returns the result JSON. Records every task."""

    handler: Callable[[Task], dict[str, Any]]
    tasks: list[Task] = field(default_factory=list[Task])

    def run(self, task: Task) -> TaskResult:
        _prepare(task)
        self.tasks.append(task)
        task.result_path.write_text(json.dumps(self.handler(task)))
        return read_result(task)


@dataclass(frozen=True)
class Runners:
    """The runner of the tester and coder tasks and the (preferably different) runner of the audit."""

    implementer: AgentRunner
    auditor: AgentRunner

    def for_role(self, role: str) -> AgentRunner:
        return self.auditor if role == "auditor" else self.implementer


def configured(root: Path) -> Runners:
    """The runners of [tool.bare] in the application's pyproject.toml."""
    config = _configuration(root)
    runner = config.get("runner", "claude")
    return Runners(implementer=_runner(config, runner), auditor=_runner(config, config.get("auditor", runner)))


def generate_graph(root: Path, prompt: str, schema: dict[str, Any], *, designer: str | None = None) -> str:
    """Ask a coding-agent CLI for schema-constrained output and return its graph JSON."""
    config = _configuration(root)
    name = designer or config.get("designer", config.get("runner", "claude"))
    if name not in STRUCTURED_DESIGNERS:
        raise UsageError(
            f"Structured graph generation is unavailable for {name!r}. "
            "Use --designer codex or --designer claude, or set [tool.bare] designer."
        )
    schema_json = json.dumps(schema)
    timeout = _timeout(config)
    with TemporaryDirectory(prefix="bare-design-") as temp:
        workdir = Path(temp)
        output = workdir / "result.json"
        if name == "codex":
            schema_file = workdir / "schema.json"
            schema_file.write_text(schema_json, encoding="utf-8")
            command = [
                "codex",
                "exec",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--output-schema",
                str(schema_file),
                "--output-last-message",
                str(output),
                "-",
            ]
        else:
            command = [
                "claude",
                "--print",
                "--no-session-persistence",
                "--tools",
                "",
                "--disallowedTools",
                "mcp__*",
                "--output-format",
                "json",
                "--json-schema",
                schema_json,
            ]
        try:
            result = subprocess.run(
                command, cwd=workdir, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=timeout
            )
        except FileNotFoundError:
            raise ToolError(f"{name} CLI was not found on PATH") from None
        except subprocess.TimeoutExpired:
            raise ToolError(f"{name} structured graph generation timed out after {timeout}s") from None
        if result.returncode:
            diagnostics = result.stderr.strip() or result.stdout.strip()
            raise ToolError(
                f"{name} structured graph generation failed (exit code {result.returncode})",
                details=[diagnostics[-4000:]] if diagnostics else [],
            )
        if name == "codex":
            try:
                return output.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                raise ToolError(f"codex returned no readable structured graph: {error}") from None
        try:
            envelope = json.loads(result.stdout)
        except ValueError:
            raise ToolError("Claude Code returned an invalid JSON response") from None
        if not isinstance(envelope, dict) or envelope.get("is_error") or "structured_output" not in envelope:
            raise ToolError("Claude Code returned no structured graph")
        return json.dumps(envelope["structured_output"])


def _configuration(root: Path) -> dict[str, Any]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text()).get("tool", {}).get("bare", {})
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise UsageError(f"cannot read [tool.bare] from pyproject.toml: {error}") from None


def _runner(config: dict[str, Any], name: Any) -> CommandRunner:
    custom = config.get("runners", {}).get(name, {}) if isinstance(name, str) else {}
    command = custom.get("command", PRESETS.get(name)) if isinstance(custom, dict) else None  # pyright: ignore[reportUnknownMemberType]
    if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):  # pyright: ignore[reportUnknownVariableType]
        raise UsageError(
            f"[tool.bare] runner {name!r}: use a preset ({', '.join(PRESETS)}) "
            f'or define [tool.bare.runners.{name}] command = [..., "{{prompt}}"]'
        )
    return CommandRunner(command=list(command), timeout=_timeout(config))  # pyright: ignore[reportUnknownArgumentType]


def _timeout(config: dict[str, Any]) -> int:
    timeout = config.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(timeout, int) or timeout <= 0:
        raise UsageError("[tool.bare] timeout must be a positive number of seconds")
    return timeout
