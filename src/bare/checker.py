"""`bare check [module]`: the deterministic checks of an application.

Every step runs and every failure is listed, so one run shows everything left
to fix: the module graph, architecture and traceability (in-process, see
architecture.py), then ruff, pyright (strict on app/), the tests (for a module:
its spec tests with 100% branch coverage of its code, then all its tests),
vulture, Bandit, Semgrep (p/fastapi) and, for the whole project, a dependency
audit. Standard library only.
"""

import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TextIO

from bare import architecture
from bare.graph import Graph
from bare.specs import Spec

Runner = Callable[[list[str], Path, Mapping[str, str] | None], int]


@dataclass(frozen=True)
class Step:
    name: str
    command: list[str]


def steps(module: str | None = None) -> list[Step]:
    code = f"app/{module}" if module else "app"
    tests = f"tests/{module}" if module else "tests"
    found = [
        Step("ruff", ["uv", "run", "ruff", "check", code, tests]),
        Step("pyright --strict", ["uv", "run", "pyright", code]),
    ]
    if module:
        found += [
            Step(
                "spec tests, branch coverage",
                [
                    *["uv", "run", "pytest", tests, "-m", "spec", "-q", "-p", "no:cacheprovider"],
                    *[f"--cov={code}", "--cov-branch", "--cov-fail-under=100", "--cov-report=term-missing"],
                ],
            ),
            Step("module tests", ["uv", "run", "pytest", tests, "-q", "-p", "no:cacheprovider"]),
            Step("vulture", ["uv", "run", "vulture", code, tests]),
        ]
    else:
        found += [
            Step("tests", ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"]),
            Step("vulture", ["uv", "run", "vulture"]),
        ]
    found += [
        Step("bandit", ["uv", "run", "bandit", "-q", "-c", "pyproject.toml", "-r", code]),
        # Semgrep does not support the newest Python yet: it runs on its own interpreter.
        Step("semgrep", ["uvx", "--python", "3.13", "semgrep", "--config", "p/fastapi", "--error", "--quiet", code]),
    ]
    if not module:
        found.append(Step("dependency audit", ["uv", "audit", "--preview-features", "audit-command"]))
    return found


@dataclass(frozen=True)
class Result:
    passed: bool
    failed: list[str]
    problems: list[str]

    def to_json(self) -> dict[str, object]:
        return {"passed": self.passed, "failed": self.failed, "problems": self.problems}


def run(
    root: Path,
    graph: Graph,
    module: str | None,
    *,
    specs: dict[str, Spec] | None,
    out: TextIO,
    runner: Runner | None = None,
    env: Mapping[str, str] | None = None,
) -> Result:
    """Runs every step against `graph` (the target graph during a change) and
    `specs` (the effective specs; None skips traceability)."""
    runner = runner or partial(run_command, out=out)
    failed: list[str] = []
    print("==> architecture and traceability", file=out, flush=True)
    problems = architecture.check(root, graph, specs=specs, modules={module} if module else None)
    for problem in problems:
        print(f"  {problem}", file=out)
    if problems:
        failed.append("architecture and traceability")
    for step in steps(module):
        print(f"==> {step.name}: {' '.join(step.command)}", file=out, flush=True)
        if runner(step.command, root, env) != 0:
            failed.append(step.name)
    print(f"\nFailed: {', '.join(failed)}" if failed else "\nAll checks passed.", file=out, flush=True)
    return Result(passed=not failed, failed=failed, problems=problems)


def run_command(command: list[str], cwd: Path, env: Mapping[str, str] | None, *, out: TextIO) -> int:
    """Streams the output of the command (stdout and stderr) into `out`, never to the process's own stdout."""
    try:
        with subprocess.Popen(
            command,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as process:
            assert process.stdout is not None
            out.writelines(process.stdout)
            out.flush()
            return process.wait()
    except FileNotFoundError:
        print(f"{command[0]}: command not found", file=out)
        return 127
