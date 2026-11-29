"""Local Docker Sandboxes for the built-in implementation agents."""

import os
import secrets
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from bare_web_py import snapshot
from bare_web_py.containers import PROJECT
from bare_web_py.errors import ToolError
from bare_web_py.openspec import REQUIRED_VERSION
from bare_web_py.telemetry import CODEX_SESSION_METADATA, codex_thread_id
from bare_web_py.workspace import task_database_url

BOOTSTRAP_TIMEOUT = 900
LOGIN_ERRORS = {
    "claude": (
        "Claude Code",
        ("not logged in", "please run /login", "invalid bearer token"),
        "Run `sbx run claude` in a terminal and enter `/login`.",
    ),
    "codex": (
        "Codex",
        ("missing bearer or basic authentication", "invalid_api_key", "sign in with chatgpt", "token_refresh_failed"),
        "Run `sbx secret set openai --oauth` in a terminal.",
    ),
    "copilot": (
        "GitHub Copilot",
        ("authentication token found but could not be validated", "bad credentials", "not logged in"),
        "Run `gh auth login`, then `sbx secret set github --command 'gh auth token'` in a terminal.",
    ),
}

# sbx exec doesn't start a login shell. Use the same private tools directory for setup and the agent.
RUN = 'export PATH="/tmp/bare-tools/bin:$PATH"; exec "$@"'
CHECK_MOUNTS = """\
if touch .bare-mount-probe 2>/dev/null; then
    rm .bare-mount-probe
    echo "the project must be mounted read-only" >&2
    exit 1
fi
for path do
    touch "$path/.bare-mount-probe"
    rm "$path/.bare-mount-probe"
done
"""
# The exec JSONL has token counters and a thread ID. The matching session file
# holds the resolved model. Copy only those metadata fields out of the sandbox.
CODEX_SESSION = """\
import json
import os
import sys
from pathlib import Path

event_type, thread_id = sys.argv[1:]
codex_root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
metadata = {}
for path in (codex_root / "sessions").rglob(f"rollout-*-{thread_id}.jsonl"):
    with path.open(encoding="utf-8", errors="replace") as session:
        for line in session:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("type") != "turn_context":
                continue
            context = record.get("payload")
            if isinstance(context, dict) and isinstance(context.get("model"), str):
                metadata = {"type": event_type, "model": context["model"], "reasoning_effort": context.get("effort")}
    break
if metadata:
    print(json.dumps(metadata))
"""
BOOTSTRAP = """\
if ! command -v uv >/dev/null; then
    mkdir -p /tmp/bare-tools/bin
    uv_container=$(docker create ghcr.io/astral-sh/uv:latest /uv)
    docker cp "$uv_container:/uv" /tmp/bare-tools/bin/uv
    docker cp "$uv_container:/uvx" /tmp/bare-tools/bin/uvx
    docker rm "$uv_container" >/dev/null
fi
if [ "$(openspec --version 2>/dev/null || true)" != "$1" ]; then
    if ! command -v npm >/dev/null; then
        mkdir -p /tmp/bare-tools
        node_container=$(docker create node:24-bookworm)
        docker cp "$node_container:/usr/local/." /tmp/bare-tools
        docker rm "$node_container" >/dev/null
    fi
    npm install --prefix /tmp/bare-tools --global "@fission-ai/openspec@$1"
fi
uv sync --locked --no-editable
docker run --detach --name bare-postgres --publish 127.0.0.1:5432:5432 --env POSTGRES_PASSWORD postgres:17
for i in $(seq 1 60); do
    if docker exec bare-postgres pg_isready -h 127.0.0.1 -U postgres >/dev/null; then
        exit 0
    fi
    sleep 1
done
echo "the sandbox test database did not start" >&2
exit 1
"""


class Sandbox:
    def __init__(self, package_mount: tuple[Path, str] | None):
        self.package_mount = package_mount

    @staticmethod
    def check_available() -> None:
        Sandbox._required(["ls"], timeout=30)

    def agent(
        self,
        command: list[str],
        cwd: Path,
        writable: tuple[str, ...],
        *,
        module: str,
        input: str | None,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        agent = command[0]
        name = f"bare-task-{secrets.token_hex(8)}"
        scopes = (*writable, ".bare")
        with TemporaryDirectory(prefix="bare-sbx-") as directory:
            root = Path(directory).resolve()
            mounts = self._mounts(root, cwd, scopes)
            self._required(
                ["create", "--name", name, "--skills", "off", "--static-mcp", "none", agent, *mounts],
                timeout=BOOTSTRAP_TIMEOUT,
            )
            try:
                self._execute(name, ["sh", "-ec", CHECK_MOUNTS, "sh", *scopes], required=True)
                password = secrets.token_hex(16)
                database = task_database_url(
                    f"postgresql+psycopg://postgres:{password}@127.0.0.1:5432/bare_test", module
                )
                env = {
                    "TEST_DATABASE_URL": database,
                    "DATABASE_URL": database,
                    "APP_ENV": "test",
                    "UV_PROJECT_ENVIRONMENT": "/tmp/bare-venv",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "COVERAGE_FILE": "/tmp/.coverage",
                    "RUFF_CACHE_DIR": "/tmp/ruff",
                }
                self._execute(
                    name,
                    ["sh", "-ec", BOOTSTRAP, "sh", REQUIRED_VERSION],
                    env={**env, "POSTGRES_PASSWORD": password},
                    required=True,
                )
                result = self._execute(
                    name, self._agent_command(command), env={**env, "UV_NO_SYNC": "1"}, input=input, timeout=timeout
                )
                if agent == "codex":
                    self._read_codex_session(name, result)
            finally:
                self._required(["rm", "--force", name], timeout=90)
            if result.returncode == 0:
                for path in scopes:
                    output = root / "edits" / path
                    if output.is_symlink() or not output.is_dir():
                        raise ToolError(f"sandbox output must be a directory: {path}")
                    if path == ".bare" and set(output.iterdir()) - {output / "result.json"}:
                        raise ToolError("the sandbox result directory may contain only result.json")
                    snapshot.manifest(output)
                snapshot.replace_subtrees(root / "edits", cwd, scopes)
            else:
                label, errors, instructions = LOGIN_ERRORS[agent]
                output = (result.stderr + "\n" + result.stdout).lower()
                if any(error in output for error in errors):
                    raise ToolError(
                        f"{label} authentication required. {instructions} Then rerun `bare-web-py implement`."
                    )
            return result

    def _read_codex_session(self, name: str, result: subprocess.CompletedProcess[str]) -> None:
        if (thread_id := codex_thread_id(result.stdout)) is None:
            return
        try:
            metadata = self._execute(
                name, ["/tmp/bare-venv/bin/python", "-c", CODEX_SESSION, CODEX_SESSION_METADATA, thread_id], timeout=10
            )
        except (subprocess.TimeoutExpired, ToolError):
            return
        if metadata.returncode == 0 and metadata.stdout.strip():
            result.stdout += "\n" + metadata.stdout

    def _mounts(self, root: Path, cwd: Path, scopes: tuple[str, ...]) -> list[str]:
        scratch = root / "scratch"
        scratch.mkdir()
        source = root / "source"
        target = PurePosixPath(PROJECT)
        mounts = [str(scratch)]
        if self.package_mount:
            package, location = self.package_mount
            package_target = PurePosixPath(location)
            if target.is_relative_to(package_target):
                snapshot.copy(package, source, snapshot.manifest(package))
                source /= target.relative_to(package_target)
                mounts.append(f"{root / 'source'}:{package_target}:ro")
            else:
                mounts.extend([f"{source}:{target}:ro", f"{package}:{package_target}:ro"])
        else:
            mounts.append(f"{source}:{target}:ro")
        files = snapshot.manifest(cwd)
        snapshot.copy(cwd, source, files)
        for relative in scopes:
            directory = relative.rstrip("/")
            (source / directory).mkdir(parents=True, exist_ok=True)
            edits = root / "edits" / directory
            original = cwd / directory
            snapshot.copy(original, edits, snapshot.manifest(original))
            mounts.append(f"{edits}:{target / directory}")
        return mounts

    @staticmethod
    def _agent_command(command: list[str]) -> list[str]:
        # The sbx mounts enforce the write scope. Agents can install tools in the VM.
        if command[0] == "codex":
            options = command[2:-1]
            sandbox = options.index("--sandbox")
            options[sandbox + 1] = "danger-full-access"
            return [*command[:2], "--skip-git-repo-check", *options, command[-1]]
        if command[0] == "claude":
            command = command.copy()
            command[command.index("--permission-mode") + 1] = "bypassPermissions"
            return command
        return [*command, "--allow-all-tools", "--disable-builtin-mcps"]

    @classmethod
    def _execute(
        cls,
        name: str,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        input: str | None = None,
        timeout: int = BOOTSTRAP_TIMEOUT,
        required: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        flags = ["--workdir", PROJECT]
        for key in env or {}:
            flags.extend(["--env", key])
        if input is not None:
            flags.append("--interactive")
        run = cls._required if required else cls._run
        return run(["exec", *flags, name, "sh", "-ec", RUN, "sh", *command], env=env, input=input, timeout=timeout)

    @classmethod
    def _required(
        cls,
        args: list[str],
        *,
        input: str | None = None,
        timeout: int,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = cls._run(args, input=input, timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            raise ToolError(f"sbx {args[0]} timed out") from None
        if result.returncode:
            diagnose = (result.stderr.strip() or result.stdout.strip())[-4000:]
            if args[0] in {"ls", "create"} and "not signed in to docker" in diagnose.lower():
                raise ToolError(
                    f"sbx {args[0]} reported that Docker Sandboxes is not signed in. "
                    "Run `sbx login`, then rerun `bare-web-py implement`."
                )
            raise ToolError(f"sbx {args[0]} failed: {diagnose}")
        return result

    @staticmethod
    def _run(
        args: list[str],
        *,
        input: str | None = None,
        timeout: int,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        settings = {**os.environ, **(env or {})}
        settings.pop("SSH_AUTH_SOCK", None)
        try:
            return subprocess.run(
                ["sbx", "--no-input", *args],
                input=input,
                stdin=subprocess.DEVNULL if input is None else None,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=settings,
            )
        except FileNotFoundError:
            raise ToolError(
                "Docker Sandboxes (sbx) is required for this runner: https://docs.docker.com/ai/sandboxes/install/"
            ) from None
