"""Docker worker execution. Only the projected workspace is mounted in a worker."""

import os
import secrets
import subprocess
import threading
import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from shutil import copy2, copytree

from bare_web_py.checker import SEMGREP_PYTHON
from bare_web_py.errors import ToolError

PROJECT = "/workspace/project"
ENVIRONMENT = "/opt/bare-venv"
PYTHON = "/opt/bare-python"
WORKER = "bare-web-py-worker:0.2"
CREDENTIALS = {
    "codex": ("OPENAI_API_KEY", "CODEX_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    "copilot": ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"),
}


DOCKERFILE = f"""FROM ghcr.io/astral-sh/uv:latest AS uv
FROM node:24-bookworm
COPY --from=uv /uv /uvx /usr/local/bin/
RUN npm install -g @openai/codex @anthropic-ai/claude-code @github/copilot
RUN mkdir -p {PROJECT}
"""


class Docker:
    def __init__(self, state: Path, project: Path, checkout: Path):
        self.state = state
        self.project = project
        self.checkout = checkout
        config = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
        self.image = config.get("tool", {}).get("bare-web-py", {}).get("docker_image", WORKER)
        if not isinstance(self.image, str) or not self.image or self.image.startswith("-"):
            raise ToolError("[tool.bare-web-py].docker_image must be a Docker image name")
        source = config.get("tool", {}).get("uv", {}).get("sources", {}).get("bare-web-py", {})
        self.local_source = source.get("path") if isinstance(source, dict) else None
        self.package_mount: tuple[Path, str] | None = None
        self.passwd: Path | None = None
        self.network = f"bare-{secrets.token_hex(8)}"
        self.volumes = {ENVIRONMENT: f"{self.network}-venv", PYTHON: f"{self.network}-python"}
        self.databases: dict[str, tuple[str, str]] = {}
        self._database_lock = threading.Lock()

    @contextmanager
    def session(self) -> Iterator[None]:
        self._ensure_image()
        self._copy_local_cli()
        self._required(["network", "create", self.network])
        try:
            self._prepare_volumes()
            self._prepare_user()
            self._sync()
            yield
        finally:
            for database, _ in self.databases.values():
                self._docker(["rm", "-f", "-v", database], timeout=30)
            for volume in self.volumes.values():
                self._docker(["volume", "rm", volume], timeout=30)
            self._docker(["network", "rm", self.network], timeout=30)

    def _prepare_volumes(self) -> None:
        for name in self.volumes.values():
            self._required(["volume", "create", name], timeout=30)
        if hasattr(os, "getuid"):
            self._required(
                [
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--user",
                    "0:0",
                    "--read-only",
                    "--cap-drop",
                    "ALL",
                    "--cap-add",
                    "CHOWN",
                    *self._volume_flags(writable=True),
                    "--entrypoint",
                    "chown",
                    self.image,
                    f"{os.getuid()}:{os.getgid()}",
                    *self.volumes,
                ],
                timeout=60,
            )

    def _prepare_user(self) -> None:
        if not hasattr(os, "getuid"):
            return
        uid, gid = os.getuid(), os.getgid()
        result = self._docker(
            [
                "run",
                "--rm",
                "--network",
                "none",
                "--read-only",
                "--entrypoint",
                "cat",
                self.image,
                "/etc/passwd",
            ],
            timeout=30,
        )
        if result.returncode:
            raise ToolError("cannot read worker user accounts", details=[self._diagnostics(result)])
        if any(line.split(":")[2:3] == [str(uid)] for line in result.stdout.splitlines()):
            return
        self.passwd = self.state / "passwd"
        self.passwd.write_text(
            result.stdout.rstrip() + f"\nbare-worker:x:{uid}:{gid}:bare-web-py worker:/tmp:/bin/sh\n"
        )

    def database_url(self, scope: str) -> str:
        with self._database_lock:
            if scope not in self.databases:
                database = f"{self.network}-db-{secrets.token_hex(6)}"
                password = secrets.token_hex(16)
                self.databases[scope] = database, password
                self._required(
                    [
                        "run",
                        "-d",
                        "--name",
                        database,
                        "--network",
                        self.network,
                        "--env",
                        "POSTGRES_PASSWORD",
                        "postgres:17",
                    ],
                    env={"POSTGRES_PASSWORD": password},
                )
                self._required(
                    [
                        "exec",
                        database,
                        "sh",
                        "-ec",
                        "for i in $(seq 1 60); do "
                        "pg_isready -h 127.0.0.1 -U postgres >/dev/null && exit; sleep 1; done; exit 1",
                    ],
                    timeout=70,
                )
            database, password = self.databases[scope]
        return f"postgresql+psycopg://postgres:{password}@{database}/bare_test"

    def agent(
        self,
        command: list[str],
        cwd: Path,
        env: Mapping[str, str],
        writable: tuple[str, ...],
        *,
        input: str | None,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        auth = {key: os.environ[key] for key in CREDENTIALS.get(Path(command[0]).name, ()) if key in os.environ}
        if command[:2] == ["codex", "exec"]:
            # The Docker mounts and process isolation are the sandbox for this invocation.
            command = [
                *command[:2],
                "--skip-git-repo-check",
                *("danger-full-access" if value == "workspace-write" else value for value in command[2:]),
            ]
        return self.run(command, cwd, {**env, **auth}, writable=(*writable, ".bare"), input=input, timeout=timeout)

    def run(
        self,
        command: list[str],
        cwd: Path,
        env: Mapping[str, str],
        *,
        writable: tuple[str, ...] = (),
        input: str | None = None,
        timeout: int = 900,
        sync: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        auditing = command[:2] == ["uv", "audit"]
        if auditing:
            cwd = self.state / "bootstrap"
            command = [*command, "--frozen"]
        venv = cwd / ".venv"
        if not (venv.is_symlink() or venv.exists()):
            venv.symlink_to(ENVIRONMENT, target_is_directory=True)
        name = f"{self.network}-worker-{secrets.token_hex(6)}"
        args = [
            "run",
            "--rm",
            "-i",
            "--name",
            name,
            "--network",
            self.network,
            "--read-only",
            "--tmpfs",
            "/tmp:rw,exec,nosuid,size=2g",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--workdir",
            PROJECT,
        ]
        if hasattr(os, "getuid"):
            args.extend(["--user", f"{os.getuid()}:{os.getgid()}"])
        if self.package_mount and (sync or auditing):
            args.extend(self._mount(*self.package_mount, False))
        if self.passwd is not None:
            args.extend(self._mount(self.passwd, "/etc/passwd", False))
        args.extend(self._mount(cwd, PROJECT, sync))
        for relative in writable:
            path = cwd / relative
            path.mkdir(parents=True, exist_ok=True)
            args.extend(self._mount(path, f"{PROJECT}/{relative.rstrip('/')}", True))
        args.extend(self._volume_flags(writable=sync))
        settings = {
            "HOME": "/tmp",
            "UV_PROJECT_ENVIRONMENT": ENVIRONMENT,
            "UV_PYTHON_INSTALL_DIR": PYTHON,
            "UV_CACHE_DIR": "/tmp/uv",
            "UV_LINK_MODE": "copy",
            "UV_NO_SYNC": "0" if sync else "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "COVERAGE_FILE": "/tmp/.coverage",
            "RUFF_CACHE_DIR": "/tmp/ruff",
            **env,
        }
        if test_url := env.get("TEST_DATABASE_URL"):
            settings.update({"APP_ENV": "test", "DATABASE_URL": test_url})
        for key in settings:
            args.extend(["--env", key])
        try:
            return self._docker([*args, self.image, *command], input=input, timeout=timeout, env=settings)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            self._docker(["rm", "-f", name], timeout=30)
            raise

    def _ensure_image(self) -> None:
        self._required(["info", "--format", "{{.ServerVersion}}"], timeout=30)
        if self._docker(["image", "inspect", self.image]).returncode == 0:
            return
        if self.image == WORKER:
            self._required(["build", "-t", self.image, "-"], input=DOCKERFILE)
        else:
            self._required(["pull", self.image])

    def _copy_local_cli(self) -> None:
        if not self.local_source:
            return
        mount_point = PurePosixPath(PROJECT)
        location = PurePosixPath(os.path.normpath(os.path.join(PROJECT, self.local_source)))
        if location == PurePosixPath("/") or location == mount_point or location.is_relative_to(mount_point):
            raise ToolError("the local bare-web-py source must be outside the application directory for Docker")
        root = (self.checkout / self.local_source).resolve()
        if not (root / "src/bare_web_py").is_dir():
            raise ToolError(f"local bare-web-py source is unavailable at {root}")
        copied = self.state / "bare-source"
        copytree(root / "src", copied / "src", dirs_exist_ok=True, ignore=lambda _, names: {"__pycache__"} & set(names))
        copy2(root / "pyproject.toml", copied / "pyproject.toml")
        if mount_point.is_relative_to(location):
            # The read-only source mount hides the mount point from the worker image.
            (copied / mount_point.relative_to(location)).mkdir(parents=True, exist_ok=True)
        self.package_mount = copied, location.as_posix()

    def _sync(self) -> None:
        # The approved lockfile determines the check environment.
        bootstrap = self.state / "bootstrap"
        bootstrap.mkdir(exist_ok=True)
        for name in ("pyproject.toml", ".python-version", "uv.lock"):
            source = self.project / name
            destination = bootstrap / name
            if source.is_file():
                copy2(source, destination)
            else:
                destination.unlink(missing_ok=True)
        commands = (
            ["uv", "sync", "--locked", "--no-editable"],
            ["uv", "python", "install", SEMGREP_PYTHON],
        )
        for command in commands:
            result = self.run(command, bootstrap, {}, sync=True)
            if result.returncode:
                raise ToolError(
                    f"{' '.join(command)} failed in the Docker worker", details=[self._diagnostics(result)]
                )

    def _volume_flags(self, *, writable: bool) -> list[str]:
        flags = []
        for path, name in self.volumes.items():
            suffix = "" if writable else ",readonly"
            flags.extend(["--mount", f"type=volume,source={name},target={path}{suffix}"])
        return flags

    @staticmethod
    def _mount(source: Path, target: str, writable: bool) -> list[str]:
        return ["--mount", f"type=bind,source={source},target={target}" + ("" if writable else ",readonly")]

    @staticmethod
    def _docker(
        args: list[str],
        *,
        input: str | None = None,
        timeout: int = 900,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["docker", *args],
                input=input,
                stdin=subprocess.DEVNULL if input is None else None,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env={**os.environ, **(env or {})},
            )
        except FileNotFoundError:
            raise ToolError("Docker is required for bare-web-py implement") from None

    def _required(
        self,
        args: list[str],
        *,
        input: str | None = None,
        timeout: int = 900,
        env: Mapping[str, str] | None = None,
    ) -> None:
        try:
            result = self._docker(args, input=input, timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            raise ToolError(f"docker {args[0]} timed out") from None
        if result.returncode:
            raise ToolError(f"docker {args[0]} failed", details=[self._diagnostics(result)])

    @staticmethod
    def _diagnostics(result: subprocess.CompletedProcess[str]) -> str:
        return (result.stderr.strip() or result.stdout.strip())[-4000:]
