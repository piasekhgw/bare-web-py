"""The installed `openspec` CLI (pinned version), called with --json.

bare-web-py never runs npx at runtime: install the pinned version with
`npm install -g @fission-ai/openspec@<REQUIRED_VERSION>`.
"""

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bare_web_py.errors import ToolError, ValidationError
from bare_web_py.specs import Delta, Spec, delta_from_json, spec_from_json

REQUIRED_VERSION = "2.1.1"
INSTALL = f"npm install -g @fission-ai/openspec@{REQUIRED_VERSION}"
# OpenSpec skills that would bypass approval, scheduling or finalization; `bare-web-py init` removes them.
BYPASS_SKILLS = ("openspec-apply-change", "openspec-archive-change", "openspec-sync-specs")
# `bare-web-py init --tools` names -> OpenSpec tool IDs.
TOOLS = {"claude": "claude", "codex": "codex", "copilot": "github-copilot", "github-copilot": "github-copilot"}

Run = Callable[[list[str], Path], subprocess.CompletedProcess[str]]


def run_command(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "OPENSPEC_TELEMETRY": "0", "NO_COLOR": "1"}
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)


class OpenSpec:
    def __init__(self, root: Path, *, run: Run = run_command, executable: str = "openspec"):
        self.root = root
        self._run_command = run
        self.executable = executable
        self._checked = False

    def at(self, root: Path) -> "OpenSpec":
        """The same CLI in another checkout (a worktree)."""
        return OpenSpec(root, run=self._run_command, executable=self.executable)

    def check_version(self) -> None:
        if self._checked:
            return
        version = self._json(["--version"], parse=False).strip().removeprefix("v")
        if version != REQUIRED_VERSION:
            raise ToolError(f"openspec {REQUIRED_VERSION} is required, found {version or 'unknown'}: {INSTALL}")
        self._checked = True

    def init(self, tools: list[str]) -> None:
        self.check_version()
        tool_ids = ",".join(sorted({TOOLS[tool] for tool in tools})) or "none"
        self._run(
            ["init", "--tools", tool_ids, "--scope", "project", "--no-animation", "--no-copilot-cloud"], check=True
        )

    def new_change(self, change_id: str) -> None:
        self.check_version()
        self._run(["new", "change", change_id], check=True)

    def validate_change(self, change_id: str) -> list[str]:
        """The issues of `openspec validate --strict`; empty if the change is valid."""
        self.check_version()
        data = self._json(["validate", change_id, "--type", "change", "--strict", "--json", "--no-interactive"])
        return [
            f"{item['id']}: {issue['level']} {issue.get('path') or ''}: {issue['message']}".replace(" :", ":")
            for item in data.get("items", [])
            for issue in item.get("issues", [])
            if issue["level"] != "INFO"
        ] or [f"{item['id']}: invalid" for item in data.get("items", []) if not item.get("valid")]

    def validate_specs(self) -> list[str]:
        self.check_version()
        data = self._json(["validate", "--specs", "--strict", "--json", "--no-interactive"])
        return [
            f"{item['id']}: {issue['level']} {issue.get('path') or ''}: {issue['message']}".replace(" :", ":")
            for item in data.get("items", [])
            for issue in item.get("issues", [])
        ]

    def change_deltas(self, change_id: str) -> list[Delta]:
        self.check_version()
        data = self._json(["show", change_id, "--type", "change", "--json", "--no-interactive"])
        return [delta_from_json(raw) for raw in data.get("deltas", [])]

    def spec_ids(self) -> list[str]:
        self.check_version()
        return sorted(item["id"] for item in self._json(["list", "--specs", "--json"]).get("specs", []))

    def spec(self, spec_id: str) -> Spec:
        self.check_version()
        return spec_from_json(self._json(["show", spec_id, "--type", "spec", "--json", "--no-interactive"]))

    def specs(self) -> dict[str, Spec]:
        return {spec_id: self.spec(spec_id) for spec_id in self.spec_ids()}

    def archive(self, change_id: str) -> None:
        self.check_version()
        self._run(["archive", change_id, "--yes"], check=True)

    def _run(self, args: list[str], *, check: bool = False) -> subprocess.CompletedProcess[str]:
        try:
            result = self._run_command([self.executable, *args], self.root)
        except FileNotFoundError:
            raise ToolError(f"openspec is not installed: {INSTALL}") from None
        if check and result.returncode != 0:
            raise ToolError(f"openspec {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
        return result

    def _json(self, args: list[str], *, parse: bool = True) -> Any:
        result = self._run(args, check=not parse)
        if not parse:
            return result.stdout
        try:
            data = json.loads(result.stdout)
        except ValueError:
            message = result.stderr.strip() or result.stdout.strip()
            raise ToolError(f"openspec {' '.join(args)} failed: {message}") from None
        if result.returncode != 0 and "items" not in data:
            messages = [item.get("message", "") for item in data.get("status", [])] or [result.stderr.strip()]
            raise ValidationError(f"openspec {args[0]} failed", details=messages)
        return data
