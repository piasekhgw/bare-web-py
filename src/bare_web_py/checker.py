"""`bare-web-py check [module]`: the deterministic checks of an application.

Every step runs and every failure is listed, so one run shows everything left
to fix: the module graph, architecture and traceability (in-process, see
architecture.py), then ruff, pyright (strict on app/), the tests (for a module:
its spec tests with 100% branch coverage of its code, then all its tests),
vulture, Bandit, Semgrep (p/fastapi) and, for the whole project, a dependency
audit.
"""

import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TextIO

from bare_web_py import architecture
from bare_web_py.graph import DependencyGraph
from bare_web_py.specs import Spec

# Semgrep uses an interpreter independent of the application's Python version.
SEMGREP_PYTHON = "3.13"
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
        Step(
            "semgrep",
            ["uvx", "--python", SEMGREP_PYTHON, "semgrep", "--config", "p/fastapi", "--error", "--quiet", code],
        ),
    ]
    if not module:
        found.append(Step("dependency audit", ["uv", "audit", "--preview-features", "audit-command"]))
    return found


@dataclass(frozen=True)
class Result:
    passed: bool
    failed: list[str]
    problems: list[str]
    performed: list[str]

    def to_json(self) -> dict[str, object]:
        return {"passed": self.passed, "failed": self.failed, "problems": self.problems}


def run(
    root: Path,
    graph: DependencyGraph,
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
    architecture_step = "architecture and traceability"
    performed = [architecture_step]
    print(f"==> {architecture_step}", file=out, flush=True)
    problems = architecture.check(root, graph, specs=specs, modules={module} if module else None)
    for problem in problems:
        print(f"  {problem}", file=out)
    if problems:
        failed.append(architecture_step)
    for step in steps(module):
        performed.append(step.name)
        print(f"==> {step.name}: {' '.join(step.command)}", file=out, flush=True)
        if runner(step.command, root, env) != 0:
            failed.append(step.name)
    print(f"\nFailed: {', '.join(failed)}" if failed else "\nAll checks passed.", file=out, flush=True)
    return Result(passed=not failed, failed=failed, problems=problems, performed=performed)


def failure_feedback(failed: list[str], output: str) -> str:
    """Use pytest's short summary and keep diagnostics for other failed checks."""
    sections: dict[str, list[str]] = {}
    section: list[str] | None = None
    for line in output.splitlines():
        if line.startswith("==> "):
            name = line.removeprefix("==> ").split(": ", 1)[0]
            section = sections.setdefault(name, []) if name in failed else None
        elif line.strip() and section is not None and not line.startswith("Failed: "):
            section.append(line.strip())

    blocks: list[str] = []
    reported: set[str] = set()
    for name, lines in sections.items():
        tests = [line for line in lines if line.startswith(("FAILED ", "ERROR "))]
        coverage = [line for line in lines if line.startswith("FAIL Required test coverage")]
        if coverage:
            coverage.extend(line for line in lines if line.startswith("app/") and "100%" not in line)
        if tests or coverage:
            # With pytest -q, summary lines can contain only the node IDs.
            errors = [line[1:].strip() for line in lines if line.startswith("E ")]
            diagnostics = []
            for line in [*tests, *coverage, *errors]:
                key = line.split(" - ", 1)[0] if line.startswith(("FAILED ", "ERROR ")) else line
                if key not in reported:
                    diagnostics.append(line)
                    reported.add(key)
        elif len(lines) > 8:
            diagnostics = [*lines[:3], "...", *lines[-5:]]
        else:
            diagnostics = lines
        if diagnostics:
            blocks.append(f"{name}:\n" + "\n".join(line[:500] for line in diagnostics))
    return "\n\n".join(blocks)[:4000]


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
