"""The interchangeable agent runner of `bare-web-py implement`: one fresh-context task
(coder or auditor of one module) per call, in its own workspace.

An agent reports by writing JSON to .bare/result.json in its workspace.
CommandRunner runs a coding-agent CLI (presets for Claude Code, Codex and
GitHub Copilot, or any command from [tool.bare-web-py.runners.<name>]); FakeRunner
runs a Python function, for tests.
"""

import json
import os
import subprocess
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Protocol

from bare_web_py.errors import ToolError, UsageError
from bare_web_py.prompts import RESULT_FILE
from bare_web_py.telemetry import agent_metrics

ROLES = ("coder", "auditor")
MODEL_ROLES = ("designer", *ROLES)
DEFAULT_TIMEOUT = 3600
STRUCTURED_DESIGNERS = ("codex", "claude")
# "{prompt}" is replaced by the prompt; without it the prompt goes to stdin.
PRESETS: dict[str, list[str]] = {
    "claude": [
        *["claude", "-p", "{prompt}", "--permission-mode", "acceptEdits"],
        *["--allowedTools", "Read,Edit,Write,Glob,Grep,Bash(uv run:*),Bash(git diff:*),Bash(git status:*)"],
    ],
    "codex": ["codex", "exec", "--json", "--sandbox", "workspace-write", "{prompt}"],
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
    execute: Callable[[list[str], str | None, int], subprocess.CompletedProcess[str]] | None = None

    @property
    def result_path(self) -> Path:
        return self.workdir / RESULT_FILE


@dataclass(frozen=True)
class TaskResult:
    ok: bool
    data: dict[str, Any]
    output: str = ""
    metrics: dict[str, Any] = field(default_factory=dict[str, Any])

    @property
    def status(self) -> str:
        return str(self.data.get("status") or self.data.get("verdict") or "failed")


class AgentRunner(Protocol):
    def run(self, task: Task) -> TaskResult: ...


def read_result(task: Task, output: str = "") -> TaskResult:
    try:
        if task.result_path.parent.is_symlink() or task.result_path.is_symlink() or not task.result_path.is_file():
            raise ValueError("task result must be a regular file")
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
    sandboxed: bool = False

    def task_metadata(self) -> dict[str, str]:
        if not self.sandboxed:
            return {}
        metadata = {"runner": self.command[0]}
        if "--model" in self.command:
            metadata["requested_model"] = self.command[self.command.index("--model") + 1]
        return metadata

    def run(self, task: Task) -> TaskResult:
        _prepare(task)
        uses_argument = any("{prompt}" in part for part in self.command)
        command = [part.replace("{prompt}", task.prompt) for part in self.command]
        if self.sandboxed and command[0] in {"claude", "copilot"}:
            command.extend(["--output-format", "json"])
        try:
            if task.execute is not None:
                completed = task.execute(command, None if uses_argument else task.prompt, self.timeout)
            else:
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
        metrics = agent_metrics(command[0], completed.stdout, completed.stderr) if self.sandboxed else {}
        output = (completed.stdout + completed.stderr)[-4000:]
        if completed.returncode != 0:
            return TaskResult(
                ok=False,
                data={"status": "failed", "reason": f"exit code {completed.returncode}"},
                output=output,
                metrics=metrics,
            )
        return replace(read_result(task, output), metrics=metrics)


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
    """The runners for implementation and independent audit."""

    implementer: AgentRunner
    auditor: AgentRunner

    def for_role(self, role: str) -> AgentRunner:
        if role == "auditor":
            return self.auditor
        return self.implementer


def configured(
    root: Path,
    model: str | None = None,
    selected_runner: str | None = None,
    role_models: Mapping[str, str] | None = None,
) -> Runners:
    """The runners of [tool.bare-web-py] in the application's pyproject.toml."""
    config = _configuration(root)
    name = selected_runner or config.get("runner", "claude")
    auditor = config.get("auditor", name)
    tools = installed_tools(root, config)
    _require_installed(name, tools)
    _require_installed(auditor, tools)
    overrides = role_models or {}
    return Runners(
        implementer=_runner(config, name, _model_for(config, "coder", overrides.get("coder"), model)),
        auditor=_runner(config, auditor, _model_for(config, "auditor", overrides.get("auditor"), model)),
    )


def designer_model(root: Path) -> str | None:
    return _model_for(_configuration(root), "designer")


def _model_for(
    config: dict[str, Any], role: str, role_override: str | None = None, shared_override: str | None = None
) -> str | None:
    for value in (role_override, shared_override, config.get(f"{role}_model"), config.get("model")):
        if value is not None:
            if not isinstance(value, str) or not value.strip() or "{prompt}" in value:
                raise UsageError(f"{role} model must be a nonempty model ID or alias")
            return value
    return None


def generate_graph(
    root: Path, prompt: str, schema: dict[str, Any], *, designer: str | None = None, model: str | None = None
) -> str:
    """Ask a CLI for a graph with a native output-schema constraint."""
    return _generate_design_json(root, prompt, schema, designer=designer, model=model, allow_copilot=False)


def generate_design(
    root: Path, prompt: str, schema: dict[str, Any], *, designer: str | None = None, model: str | None = None
) -> str:
    """Ask the selected designer to return a complete design."""
    return _generate_design_json(root, prompt, schema, designer=designer, model=model, allow_copilot=True)


def _generate_design_json(
    root: Path, prompt: str, schema: dict[str, Any], *, designer: str | None, model: str | None, allow_copilot: bool
) -> str:
    config = _configuration(root)
    name = designer or config.get("designer", config.get("runner", "claude"))
    _require_installed(name, installed_tools(root, config))
    if name not in STRUCTURED_DESIGNERS and not (name == "copilot" and allow_copilot):
        raise UsageError(
            f"Structured graph generation is unavailable for {name!r}. "
            "Use --designer codex or --designer claude, or set [tool.bare-web-py] designer."
        )
    model = _model_for(config, "designer", model)
    schema_json = json.dumps(schema)
    timeout = _timeout(config)
    with TemporaryDirectory(prefix="bare-web-py-design-") as temp:
        workdir = Path(temp)
        output = workdir / "result.json"
        if name == "codex":
            schema_file = workdir / "schema.json"
            schema_file.write_text(schema_json, encoding="utf-8")
            command = [
                "codex",
                "exec",
                *_model_args(model),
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
        elif name == "claude":
            command = [
                "claude",
                *_model_args(model),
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
        else:
            command = [
                "copilot",
                *_model_args(model),
                "--silent",
                "--disable-builtin-mcps",
                "--available-tools=glob",
            ]
        try:
            result = subprocess.run(
                command,
                cwd=workdir,
                input=f"{prompt}\n\nReturn only JSON matching this schema:\n{schema_json}"
                if name == "copilot"
                else prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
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
        if name == "copilot":
            return result.stdout.strip()
        try:
            envelope = json.loads(result.stdout)
        except ValueError:
            raise ToolError("Claude Code returned an invalid JSON response") from None
        if not isinstance(envelope, dict) or envelope.get("is_error") or "structured_output" not in envelope:
            raise ToolError("Claude Code returned no structured graph")
        return json.dumps(envelope["structured_output"])


def _configuration(root: Path) -> dict[str, Any]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text()).get("tool", {}).get("bare-web-py", {})
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise UsageError(f"cannot read [tool.bare-web-py] from pyproject.toml: {error}") from None


def installed_tools(root: Path, config: dict[str, Any]) -> set[str] | None:
    if "tools" in config:
        tools = config["tools"]
        if (
            not isinstance(tools, list)
            or not tools
            or not all(isinstance(tool, str) and tool in PRESETS for tool in tools)
        ):
            raise UsageError("[tool.bare-web-py] tools must be a nonempty list of claude, codex or copilot")
        return set(tools)

    # Earlier versions recorded the integration selection only in OpenSpec's marker.
    marker = root / ".agents" / "skills" / ".openspec-target"
    try:
        lines = marker.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as error:
        raise UsageError(f"cannot read installed tools from {marker}: {error}") from None

    names = {line.strip().partition(" ")[0] for line in lines}
    if "github-copilot" in names:
        names.add("copilot")
    return names.intersection(PRESETS)


def _require_installed(name: Any, tools: set[str] | None) -> None:
    if tools is not None and (not isinstance(name, str) or name not in tools):
        installed = ", ".join(sorted(tools)) or "(none)"
        raise UsageError(f"agent {name!r} is not enabled for this project; available tools: {installed}")


def _runner(config: dict[str, Any], name: Any, model: str | None) -> CommandRunner:
    custom = config.get("runners", {}).get(name, {}) if isinstance(name, str) else {}
    command = custom.get("command", PRESETS.get(name)) if isinstance(custom, dict) else None  # pyright: ignore[reportUnknownMemberType]
    if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):  # pyright: ignore[reportUnknownVariableType]
        raise UsageError(
            f"[tool.bare-web-py] runner {name!r}: use a preset ({', '.join(PRESETS)}) "
            f'or define [tool.bare-web-py.runners.{name}] command = [..., "{{prompt}}"]'
        )
    if model is not None:
        if "command" in custom:
            raise UsageError(f"--model is unavailable for custom runner {name!r}; set its model in its command")
        flags_start = 2 if name == "codex" else 1
        command = [*command[:flags_start], *_model_args(model), *command[flags_start:]]
    return CommandRunner(
        command=list(command),  # pyright: ignore[reportUnknownArgumentType]
        timeout=_timeout(config),
        sandboxed="command" not in custom,
    )


def _model_args(model: str | None) -> list[str]:
    if model is None:
        return []
    if not model.strip() or "{prompt}" in model:
        raise UsageError("--model requires a valid model ID or alias")
    return ["--model", model]


def _timeout(config: dict[str, Any]) -> int:
    timeout = config.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(timeout, int) or timeout <= 0:
        raise UsageError("[tool.bare-web-py] timeout must be a positive number of seconds")
    return timeout
