"""Deterministic scheduling over an approved file snapshot and isolated module workers."""

import ast
import io
import json
import os
import shutil
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

from bare import architecture, checker, prompts, snapshot
from bare.approval import Approvals
from bare.containers import Docker
from bare.design import Design
from bare.design import validate as validate_design
from bare.errors import ApprovalError, ImplementationError, ToolError
from bare.graph import Module
from bare.openspec import OpenSpec
from bare.project import DRAFT_GRAPH_PATH, GRAPH_PATH, Project, validate_change_id
from bare.runner import Runners, Task, TaskResult
from bare.status import Event, Journal, detail, event_path, render_event
from bare.workspace import outside_scope, slug, task_database_url, write_scope

DONE = "done"
MAX_FEEDBACK = 6000


@dataclass
class State:
    change: str
    baseline: str
    modules: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])

    def done(self, module: str) -> bool:
        return self.modules.get(module, {}).get("status") == DONE


@dataclass(frozen=True)
class CheckOutput:
    passed: bool
    failed: list[str]
    output: str


@dataclass(frozen=True)
class Outcome:
    module: str
    status: str  # done | failed | needs_design | blocked
    detail: str = ""


class Implementation:
    def __init__(
        self,
        project: Project,
        *,
        openspec: OpenSpec,
        runners: Runners,
        approvals: Approvals | None = None,
        request_approval: Callable[[Design, ApprovalError], None] | None = None,
        command_runner: checker.Runner | None = None,
        out: Callable[[str], None] = print,
        max_attempts: int = 3,
        jobs: int | None = None,
    ):
        self.project = project
        self.openspec = openspec
        self.runners = runners
        self.approvals = approvals or Approvals(project)
        self.request_approval = request_approval
        self.command_runner = command_runner
        self.max_attempts = max_attempts
        self.jobs = jobs or min(4, os.cpu_count() or 1)
        self.docker: Docker | None = None
        self._out = out
        self._journal: Journal | None = None

    # -- orchestration -----------------------------------------------------

    def run(self, change_id: str) -> dict[str, Any]:
        validate_change_id(change_id)
        lock = self.project.state_dir / "implement.lock"
        try:
            lock.mkdir(parents=True)
        except FileExistsError:
            raise ToolError(
                f"implementation is locked at {lock}; remove it only if no implementation is running"
            ) from None
        try:
            return self._run_with_status(change_id)
        finally:
            lock.rmdir()

    def _run_with_status(self, change_id: str) -> dict[str, Any]:
        self._journal = Journal(
            event_path(self.project, change_id), change_id, self._out, on_event=self._report_progress
        )
        try:
            result = self._run(change_id)
        except KeyboardInterrupt:
            self._emit("run_finished", status="interrupted")
            raise
        except Exception as error:
            status = "needs_design" if isinstance(error, ImplementationError) and error.needs_design else "failed"
            self._emit("run_finished", status=status, detail=detail(str(error)))
            raise
        else:
            self._emit("run_finished", status="done", archived=result["archived"])
            return result
        finally:
            self._journal = None

    def _run(self, change_id: str) -> dict[str, Any]:
        run_dir = self._run_dir(change_id)
        snapshot.recover_publication(self.project.root, run_dir / "baseline", run_dir / "final")
        design = validate_design(self.project, self.openspec, change_id)
        state = self._authorized_state(design)
        baseline = Project(run_dir / "baseline")
        design = validate_design(baseline, self.openspec.at(baseline.root), change_id)
        modules = [id for level in design.plan.levels for id in level] + design.plan.features + design.plan.recheck
        self._emit(
            "plan", baseline=state.baseline, modules={id: "done" if state.done(id) else "pending" for id in modules}
        )
        self._emit("phase", phase="prepare")
        combined = run_dir / "combined"
        self._assemble(combined, state, design)
        self.docker = Docker(run_dir, combined, self.project.root) if self.command_runner is None else None
        with self.docker.session() if self.docker else nullcontext():
            for number, level in enumerate(design.plan.levels):
                if level:
                    self._emit("phase", phase="capabilities", level=number)
                    self._phase(design, state, combined, level)
            if design.plan.features:
                self._emit("phase", phase="features")
                self._phase(design, state, combined, design.plan.features)
            self._recheck(design, state, combined)
            self._finalize(design, combined)
        # Keep the per-role diagnostics available after the temporary build is removed.
        for name in ("baseline", "combined", "modules", "tasks", "final", "bootstrap", "venv", "python", "bare-source"):
            shutil.rmtree(run_dir / name, ignore_errors=True)
        (run_dir / "state.json").unlink(missing_ok=True)
        return {
            "change": change_id,
            "plan": design.plan.to_json(),
            "modules": {id: state.modules[id] for id in sorted(state.modules)},
            "baseline": state.baseline,
            "archived": True,
        }

    def _authorized_state(self, design: Design) -> State:
        change_id = design.change_id
        try:
            approval = self.approvals.verify(change_id)
            return self._start(change_id, approval.baseline)
        except ApprovalError as error:
            if self.request_approval is None:
                raise
            self.request_approval(design, error)

        approval = self.approvals.verify(change_id)
        return self._start(change_id, approval.baseline, restart=True)

    def _start(self, change_id: str, baseline: str, *, restart: bool = False) -> State:
        state = self._load_state(change_id)
        run_dir = self._run_dir(change_id)
        base = run_dir / "baseline"
        if not restart and state is not None and state.baseline == baseline and base.is_dir():
            if snapshot.fingerprint(snapshot.manifest(base)) != baseline:
                raise ApprovalError("the approved snapshot changed since it was saved")
            return state
        files = snapshot.manifest(self.project.root)
        if snapshot.fingerprint(files) != baseline:
            raise ApprovalError(
                "the working files differ from the approved baseline; "
                f"review the change and invoke bare implement {change_id} again"
            )
        run_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=run_dir) as directory:
            staged = Path(directory) / "baseline"
            snapshot.copy(self.project.root, staged, files)
            if snapshot.fingerprint(snapshot.manifest(staged)) != baseline:
                raise ApprovalError("working files changed while copying the approved snapshot")
            shutil.rmtree(base, ignore_errors=True)
            staged.rename(base)
        state = State(change=change_id, baseline=baseline)
        self._save_state(state)
        return state

    def _assemble(self, root: Path, state: State, design: Design) -> None:
        run_dir = self._run_dir(design.change_id)
        shutil.rmtree(root, ignore_errors=True)
        base = run_dir / "baseline"
        snapshot.copy(base, root, snapshot.manifest(base))
        for module_id, module in design.target.modules.items():
            if state.done(module_id) and module_id not in design.plan.recheck:
                source = run_dir / "modules" / slug(module_id)
                snapshot.replace_subtrees(source, root, (module.code_dir, module.tests_dir))
        self._write_registration(root, design, state)

    def _phase(self, design: Design, state: State, root: Path, modules: list[str]) -> None:
        self.approvals.verify(design.change_id)
        pending = [id for id in modules if not state.done(id)]
        blocked = [
            id
            for id in pending
            if any(
                state.modules.get(dependency, {}).get("status") not in (None, DONE)
                for dependency in design.target.modules[id].dependency_ids
            )
        ]
        runnable = [id for id in pending if id not in blocked]
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            outcomes = list(pool.map(partial(self._module, design, root), runnable))
        outcomes += [Outcome(id, "blocked", "a dependency failed") for id in blocked]
        for outcome in outcomes:
            if outcome.status == DONE:
                module = design.target.modules[outcome.module]
                run_dir = self._run_dir(design.change_id)
                source = run_dir / "tasks" / slug(outcome.module)
                accepted = run_dir / "modules" / slug(outcome.module)
                snapshot.replace_subtrees(source, accepted, (module.code_dir, module.tests_dir))
                shutil.rmtree(source, ignore_errors=True)
            state.modules[outcome.module] = {"status": outcome.status, "detail": outcome.detail}
            self._emit("module_finished", module=outcome.module, status=outcome.status, detail=detail(outcome.detail))
        self._save_state(state)
        self._assemble(root, state, design)
        failed = [outcome for outcome in outcomes if outcome.status != DONE]
        if failed:
            raise ImplementationError(
                f"{len(failed)} module(s) did not pass; rerun `bare implement {design.change_id}` to resume",
                details=[f"{outcome.module}: {outcome.status}: {outcome.detail}" for outcome in failed],
                needs_design=any(outcome.status == "needs_design" for outcome in failed),
            )
        for id in runnable:
            result = self._check(root, design, id, "level-check")
            if not result.passed:
                state.modules[id] = {
                    "status": "failed",
                    "detail": "checks failed after merging: " + ", ".join(result.failed),
                }
                self._save_state(state)
                self._emit("module_finished", module=id, status="failed", detail=detail(", ".join(result.failed)))
                raise ImplementationError(f"{id}: checks failed after merging", details=result.failed)

    # -- one module ----------------------------------------------------------

    def _module(self, design: Design, root: Path, module_id: str) -> Outcome:
        module = design.target.modules[module_id]
        workspace = self._run_dir(design.change_id) / "tasks" / slug(module_id)
        try:
            shutil.rmtree(workspace, ignore_errors=True)
            self._project_module(root, workspace, design, module)
            return self._module_tasks(design, module, workspace)
        except Exception as error:
            return Outcome(module_id, "failed", f"{type(error).__name__}: {error}")

    @staticmethod
    def _project_module(root: Path, workspace: Path, design: Design, module: Module) -> None:
        graph = design.target.modules
        selected = {module.id}
        # Shared bootstrap and fixtures also need their runtime imports.
        for path in [*sorted((root / "app").glob("*.py")), root / "tests/conftest.py"]:
            if not path.is_file():
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
                for name in names:
                    parts = name.split(".")
                    if parts[0] == "app" and len(parts) >= 3:
                        candidate = "/".join(parts[1:3])
                        if candidate in graph and candidate.startswith("capabilities/"):
                            selected.add(candidate)
        pending = list(selected)
        while pending:
            for dependency in graph[pending.pop()].dependency_ids:
                if dependency not in selected:
                    selected.add(dependency)
                    pending.append(dependency)
        shared = {"AGENTS.md", "pyproject.toml", "uv.lock", ".python-version", "alembic.ini"}
        paths = []
        files = snapshot.manifest(root)
        for name in files:
            if name in {GRAPH_PATH.as_posix(), DRAFT_GRAPH_PATH.as_posix()}:
                continue
            parts = name.split("/")
            if name in shared or parts[0] == "static":
                paths.append(name)
            elif parts[0] in {"app", "tests"}:
                if len(parts) >= 4 and parts[1] in {"features", "capabilities"}:
                    id = "/".join(parts[1:3])
                    if (parts[0] == "app" and id in selected) or id == module.id:
                        paths.append(name)
                elif parts[0] == "app" or parts[-1] == "conftest.py" or not parts[-1].startswith("test_"):
                    paths.append(name)
        snapshot.copy(root, workspace, paths)
        features = (module,) if module.type == "feature" else ()
        developing = module.name if module.type == "feature" else None
        (workspace / "app" / "entrypoints.py").write_text(
            architecture.entrypoints_source(features, developing=developing)
        )

    def _module_tasks(self, design: Design, module: Module, workspace: Path) -> Outcome:
        change = design.change_id
        has_tests = (self.project.root / module.tests_dir).is_dir()
        feedback: str | None = None
        tests_feedback: str | None = None
        for attempt in range(1, self.max_attempts + 1):
            if attempt == 1 or tests_feedback:
                prompt = prompts.tester(change, module, design.specs, has_tests=has_tests, feedback=tests_feedback)
                result, problem = self._task(workspace, change, "tester", module, prompt, attempt)
                if problem:
                    tests_feedback = problem
                    continue
                tests_feedback = None
                # Without the module's code the spec tests must fail, or they prove nothing.
                if (
                    not (workspace / module.code_dir).exists()
                    and self._command(
                        ["uv", "run", "pytest", module.tests_dir, "-m", "spec", "-q"], workspace, module.id
                    )
                    == 0
                ):
                    tests_feedback = "The spec tests pass without the module's implementation: they prove nothing."
                    continue
            prompt = prompts.coder(change, module, design.specs, feedback=feedback)
            result, problem = self._task(workspace, change, "coder", module, prompt, attempt)
            if problem:
                feedback = problem
                continue
            if result.status == "needs_design":
                return Outcome(module.id, "needs_design", str(result.data.get("reason", "")))
            if result.status == "test_defect":
                tests_feedback = "The coder reports a defective test: " + str(result.data.get("reason", ""))
                continue
            if result.status != DONE:
                feedback = f"The coder reported {result.status!r}: {result.data.get('reason', '')}"
                continue
            checks = self._check(workspace, design, module.id, f"check-{attempt}")
            if not checks.passed:
                feedback = f"`bare check {module.id}` failed: {', '.join(checks.failed)}\n{checks.output}"
                continue
            prompt = prompts.auditor(change, module, design.specs)
            result, problem = self._task(workspace, change, "auditor", module, prompt, attempt)
            if problem:
                feedback = problem
                continue
            if result.status == "accepted":
                return Outcome(module.id, DONE, str(result.data.get("summary", "")))
            feedback = "The independent audit rejected the module:\n" + json.dumps(result.data, indent=2)[:MAX_FEEDBACK]
        return Outcome(module.id, "failed", (feedback or tests_feedback or "")[:MAX_FEEDBACK])

    def _task(
        self, workspace: Path, change: str, role: str, module: Module, prompt: str, attempt: int
    ) -> tuple[TaskResult, str | None]:
        fields = {"module": module.id, "role": role, "attempt": attempt}
        self._emit("task_started", **fields, status="running")
        try:
            result, problem = self._execute_task(workspace, change, role, module, prompt, attempt)
        except Exception as error:
            self._emit("task_finished", **fields, status="failed", detail=detail(str(error)))
            raise
        message = problem or result.data.get("reason") or result.data.get("summary") or ""
        if not problem and result.status == "rejected":
            findings = result.data.get("findings")
            if isinstance(findings, list) and findings and isinstance(findings[0], dict):
                message = findings[0].get("message") or message
        self._emit(
            "task_finished",
            **fields,
            status="failed" if problem else detail(result.status),
            detail=detail(str(message)),
        )
        return result, problem

    def _execute_task(
        self, workspace: Path, change: str, role: str, module: Module, prompt: str, attempt: int
    ) -> tuple[TaskResult, str | None]:
        before = snapshot.manifest(workspace)
        shutil.rmtree(workspace / ".bare", ignore_errors=True)
        scopes = write_scope(role, module.id)
        env = self._env(module.id)

        def execute(command: list[str], input: str | None, timeout: int):
            assert self.docker is not None
            return self.docker.agent(command, workspace, env, scopes, input=input, timeout=timeout)

        task = Task(
            role=role,
            module=module.id,
            prompt=prompt,
            workdir=workspace,
            env=env,
            execute=execute if self.docker is not None else None,
        )
        with TemporaryDirectory(dir=workspace.parent, prefix="rollback-") as directory:
            original = Path(directory)
            snapshot.copy(workspace, original, before)
            result = self.runners.for_role(role).run(task)
            self._log_path(change, module.id, f"{role}-{attempt}").write_text(
                f"{prompt}\n\n--- result ---\n{json.dumps(result.data, indent=2)}\n\n--- output ---\n{result.output}"
            )
            violations = outside_scope(snapshot.changes(before, snapshot.manifest(workspace)), scopes)
            if violations or not result.ok:
                shutil.rmtree(workspace)
                snapshot.copy(original, workspace, before)
                if violations:
                    return (
                        result,
                        f"The {role} changed files outside its write scope (discarded): {', '.join(violations)}",
                    )
                return result, f"The {role} task failed: {result.data.get('reason', '')}\n{result.output[-2000:]}"
        return result, None

    @staticmethod
    def _write_registration(root: Path, design: Design, state: State) -> None:
        """Retain current features until finalization and expose additions as they are implemented."""
        features = {feature.id: feature for feature in design.current.features}
        for feature in design.target.features:
            if state.done(feature.id):
                features[feature.id] = feature
        source = architecture.entrypoints_source(features.values())
        (root / "app" / "entrypoints.py").write_text(source)

    # -- checks ----------------------------------------------------------------

    def _check(self, root: Path, design: Design, module: str | None, stage: str) -> CheckOutput:
        fields = {"module": module, "stage": stage}
        self._emit("check_started", **fields, status="running")
        buffer = io.StringIO()
        try:
            result = checker.run(
                root,
                design.target,
                module,
                specs=design.specs,
                out=buffer,
                runner=lambda command, cwd, _: self._command(command, cwd, module or "finalize", out=buffer),
            )
            self._log_path(design.change_id, module or "finalize", stage).write_text(buffer.getvalue())
        except Exception as error:
            self._emit("check_finished", **fields, status="failed", detail=detail(str(error)))
            raise
        self._emit(
            "check_finished",
            **fields,
            status="passed" if result.passed else "failed",
            detail=detail(", ".join(result.failed)),
        )
        return CheckOutput(result.passed, result.failed, buffer.getvalue()[-MAX_FEEDBACK:])

    def _recheck(self, design: Design, state: State, root: Path) -> None:
        pending = [id for id in design.plan.recheck if not state.done(id)]
        if pending:
            self._emit("phase", phase="recheck")
        for id in pending:
            result = self._check(root, design, id, "recheck")
            state.modules[id] = {"status": DONE if result.passed else "failed", "detail": "recheck"}
            self._emit(
                "module_finished",
                module=id,
                status=state.modules[id]["status"],
                detail=detail(", ".join(result.failed)),
            )
            self._save_state(state)
            if not result.passed:
                raise ImplementationError(f"{id} (unchanged) fails after the change", details=result.failed)

    # -- finalization ---------------------------------------------------------

    def _finalize(self, design: Design, combined: Path) -> None:
        self.approvals.verify(design.change_id)
        self._emit("phase", phase="finalize")
        run_dir = self._run_dir(design.change_id)
        root = run_dir / "final"
        shutil.rmtree(root, ignore_errors=True)
        snapshot.copy(combined, root, snapshot.manifest(combined))
        for id in design.plan.removed:
            for directory in (f"app/{id}", f"tests/{id}"):
                shutil.rmtree(root / directory, ignore_errors=True)
        (root / "app" / "entrypoints.py").write_text(architecture.entrypoints_source(design.target.features))
        result = self._check(root, design, None, "check")
        if not result.passed:
            raise ImplementationError("the whole-project check failed at finalization", details=result.failed)
        self.openspec.at(root).archive(design.change_id)
        for id in design.plan.removed:
            shutil.rmtree(root / "openspec" / "specs" / id, ignore_errors=True)
        project = Project(root)
        previous = project.graph_path
        graph_path = project.root / GRAPH_PATH
        project.draft_graph_path.replace(graph_path)
        if previous != graph_path:
            previous.unlink()
        self.approvals.verify(design.change_id)
        snapshot.publish(self.project.root, run_dir / "baseline", root)

    def _env(self, name: str) -> dict[str, str]:
        if self.docker is not None:
            url = self.docker.database_url(name)
        else:
            config = tomllib.loads((self.project.root / "pyproject.toml").read_text()).get("project", {})
            project_name = str(config.get("name", "app")).replace("-", "_")
            url = os.environ.get("TEST_DATABASE_URL", f"postgresql+psycopg://localhost/{project_name}_test")
        return {"TEST_DATABASE_URL": task_database_url(url, slug(name)), "UV_NO_SYNC": "1"}

    def _command(self, command: list[str], cwd: Path, name: str, *, out: io.StringIO | None = None) -> int:
        env = self._env(name)
        if self.command_runner is not None:
            return self.command_runner(command, cwd, env)
        assert self.docker is not None
        result = self.docker.run(command, cwd, env)
        if out is not None:
            out.write(result.stdout)
            out.write(result.stderr)
        return result.returncode

    # -- state ------------------------------------------------------------------

    def _run_dir(self, change_id: str) -> Path:
        return self.project.state_dir / "runs" / change_id

    def _log_path(self, change_id: str, module: str, name: str) -> Path:
        path = self._run_dir(change_id) / "logs" / f"{slug(module)}-{name}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _load_state(self, change_id: str) -> State | None:
        path = self._run_dir(change_id) / "state.json"
        try:
            data = json.loads(path.read_text())
            return State(**data)
        except (OSError, ValueError, TypeError):
            return None

    def _save_state(self, state: State) -> None:
        path = self._run_dir(state.change) / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump({"change": state.change, "baseline": state.baseline, "modules": state.modules}, file)
                file.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    def _report_progress(self, event: Event) -> None:
        if line := render_event(event):
            self._out(line)

    def _emit(self, event: str, **fields: Any) -> None:
        if self._journal is not None:
            self._journal.emit(event, **fields)
