"""`bare implement <change-id>`: the deterministic execution of an approved change.

1. Verify the design, the human approval and the baseline (HEAD is the
   approved revision, or the revision a previous run of this change left).
2. Capabilities by topological level, the tasks of a level in parallel;
   advance only when every module of the level passed.
3. Affected features in parallel.
4. Recheck the unchanged dependents of affected modules.
5. Finalize: register entrypoints, remove deleted modules, check the project,
   archive the change with OpenSpec, promote the draft graph and merge.

Each module runs fresh-context tester, coder and auditor tasks in its own git
worktree; bare validates every diff against the task's write scope, runs the
checks and merges centrally. Progress in .bare/runs/<change>/state.json makes
a rerun resume: verified modules are not redone.
"""

import io
import json
import os
import shutil
import threading
import tomllib
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from bare import architecture, checker, prompts
from bare.approval import Approvals, is_approved_input
from bare.design import Design
from bare.design import validate as validate_design
from bare.errors import ApprovalError, ImplementationError, ToolError
from bare.git import Git
from bare.graph import Module
from bare.openspec import OpenSpec
from bare.project import Project
from bare.runner import Runners, Task, TaskResult
from bare.status import Event, Journal, detail, event_path, render_event
from bare.workspace import Workspace, outside_scope, slug, task_database_url, write_scope

DONE = "done"
MAX_FEEDBACK = 6000


@dataclass
class State:
    change: str
    baseline: str
    head: str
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
    commit: str | None = None


class Implementation:
    def __init__(
        self,
        project: Project,
        *,
        openspec: OpenSpec,
        runners: Runners,
        approvals: Approvals | None = None,
        command_runner: checker.Runner | None = None,
        out: Callable[[str], None] = print,
        max_attempts: int = 3,
        jobs: int | None = None,
    ):
        self.project = project
        self.openspec = openspec
        self.runners = runners
        self.approvals = approvals or Approvals(project)
        self.command_runner = command_runner
        self.max_attempts = max_attempts
        self.jobs = jobs or min(4, os.cpu_count() or 1)
        self.git = Git(project.root)
        self._out = out
        self._git_lock = threading.Lock()
        self._journal: Journal | None = None

    # -- orchestration -----------------------------------------------------

    def run(self, change_id: str) -> dict[str, Any]:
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
        design = validate_design(self.project, self.openspec, change_id)
        approval = self.approvals.verify(change_id)
        state = self._start(change_id, approval.baseline)
        modules = [id for level in design.plan.levels for id in level] + design.plan.features + design.plan.recheck
        self._emit(
            "plan", baseline=state.baseline, modules={id: "done" if state.done(id) else "pending" for id in modules}
        )
        self._emit("phase", phase="prepare")
        self._ensure_environment()
        for number, level in enumerate(design.plan.levels):
            if not level:
                continue
            self._emit("phase", phase="capabilities", level=number)
            self._phase(design, state, level)
        if design.plan.features:
            self._emit("phase", phase="features")
            self._phase(design, state, design.plan.features)
        self._recheck(design, state)
        archived = self._finalize(design, state)
        shutil.rmtree(self._run_dir(change_id), ignore_errors=True)
        return {
            "change": change_id,
            "plan": design.plan.to_json(),
            "modules": {id: state.modules[id] for id in sorted(state.modules)},
            "head": self.git.head(),
            "archived": archived,
        }

    def _start(self, change_id: str, baseline: str) -> State:
        if not self.git.is_clean():
            raise ToolError("the working tree has uncommitted changes", details=self.git.status())
        state = self._load_state(change_id)
        head = self.git.head()
        if state is None or state.baseline != baseline:
            if head != baseline:
                raise ApprovalError(
                    f"HEAD {head[:12]} is not the approved baseline {baseline[:12]}: "
                    f"a human approves the current revision with `bare approve {change_id}`"
                )
            state = State(change=change_id, baseline=baseline, head=head)
            self._save_state(state)
        elif head != state.head:
            raise ApprovalError(
                f"HEAD {head[:12]} moved outside bare since its last run of {change_id} ({state.head[:12]}); "
                f"restore it or have a human approve again"
            )
        touched = [path for path in self.git.changed_paths(baseline) if is_approved_input(path, change_id)]
        if touched:
            raise ApprovalError("approved inputs changed since the baseline", details=touched)
        return state

    def _phase(self, design: Design, state: State, modules: list[str]) -> None:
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
        base = self.git.head()
        runnable = [id for id in pending if id not in blocked]
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            outcomes = list(pool.map(partial(self._module, design, state, base), runnable))
        outcomes += [Outcome(id, "blocked", "a dependency failed") for id in blocked]
        for outcome in outcomes:
            if outcome.status == DONE and outcome.commit:
                # Central merge of the module's write scope only (validated per task).
                workspace = Workspace(self.project, design.change_id, outcome.module)
                module = design.target.modules[outcome.module]
                self.git.take_paths(workspace.branch, [module.code_dir, module.tests_dir], f"bare: {module.id}")
                workspace.remove()
            state.modules[outcome.module] = {"status": outcome.status, "detail": outcome.detail}
            self._emit("module_finished", module=outcome.module, status=outcome.status, detail=detail(outcome.detail))
        if any(design.target.modules[outcome.module].type == "feature" for outcome in outcomes):
            self._write_registration(self.project.root, design, state)
            self.git.commit_all(f"bare: register the features of {design.change_id}")
        state.head = self.git.head()
        self._save_state(state)
        failed = [outcome for outcome in outcomes if outcome.status != DONE]
        if failed:
            raise ImplementationError(
                f"{len(failed)} module(s) did not pass; rerun `bare implement {design.change_id}` to resume",
                details=[f"{outcome.module}: {outcome.status}: {outcome.detail}" for outcome in failed],
                needs_design=any(outcome.status == "needs_design" for outcome in failed),
            )
        for id in runnable:
            result = self._check(self.project.root, design, id, "level-check")
            if not result.passed:
                state.modules[id] = {
                    "status": "failed",
                    "detail": "checks failed after merging: " + ", ".join(result.failed),
                }
                self._save_state(state)
                self._emit("module_finished", module=id, status="failed", detail=detail(", ".join(result.failed)))
                raise ImplementationError(f"{id}: checks failed after merging", details=result.failed)

    # -- one module ----------------------------------------------------------

    def _module(self, design: Design, state: State, base: str, module_id: str) -> Outcome:
        module = design.target.modules[module_id]
        workspace = Workspace(self.project, design.change_id, module_id)
        try:
            with self._git_lock:
                workspace.create(base)
            self._link_environment(workspace.path)
            if module.type == "feature":  # its tests reach it through app/entrypoints.py
                self._write_registration(workspace.path, design, state, module_id)
                base = workspace.commit(f"bare: register {module_id} in its workspace")
            return self._module_tasks(design, module, workspace, base)
        except Exception as error:  # a failed task must not stop the other tasks of the level
            return Outcome(module_id, "failed", f"{type(error).__name__}: {error}")

    def _module_tasks(self, design: Design, module: Module, workspace: Workspace, base: str) -> Outcome:
        change = design.change_id
        has_tests = (self.project.root / module.tests_dir).is_dir()
        feedback: str | None = None
        tests_feedback: str | None = None
        commit = base
        for attempt in range(1, self.max_attempts + 1):
            if attempt == 1 or tests_feedback:
                prompt = prompts.tester(change, module, design.specs, has_tests=has_tests, feedback=tests_feedback)
                result, commit, problem = self._task(workspace, "tester", module, prompt, commit, attempt)
                if problem:
                    tests_feedback = problem
                    continue
                tests_feedback = None
                # Without the module's code the spec tests must fail, or they prove nothing.
                if (
                    not (workspace.path / module.code_dir).exists()
                    and self._command(["uv", "run", "pytest", module.tests_dir, "-m", "spec", "-q"], workspace) == 0
                ):
                    tests_feedback = "The spec tests pass without the module's implementation: they prove nothing."
                    continue
            prompt = prompts.coder(change, module, design.specs, feedback=feedback)
            result, commit, problem = self._task(workspace, "coder", module, prompt, commit, attempt)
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
            checks = self._check(workspace.path, design, module.id, f"check-{attempt}")
            if not checks.passed:
                feedback = f"`bare check {module.id}` failed: {', '.join(checks.failed)}\n{checks.output}"
                continue
            prompt = prompts.auditor(change, module, design.specs)
            result, _, problem = self._task(workspace, "auditor", module, prompt, commit, attempt)
            if problem:
                feedback = problem
                continue
            if result.status == "accepted":
                return Outcome(module.id, DONE, str(result.data.get("summary", "")), commit=commit)
            feedback = "The independent audit rejected the module:\n" + json.dumps(result.data, indent=2)[:MAX_FEEDBACK]
        return Outcome(module.id, "failed", (feedback or tests_feedback or "")[:MAX_FEEDBACK])

    def _task(
        self, workspace: Workspace, role: str, module: Module, prompt: str, commit: str, attempt: int
    ) -> tuple[TaskResult, str, str | None]:
        """Runs one agent task; returns its result, the new commit and a problem (None if acceptable)."""
        fields = {"module": module.id, "role": role, "attempt": attempt}
        self._emit("task_started", **fields, status="running")
        try:
            result, commit, problem = self._execute_task(workspace, role, module, prompt, commit, attempt)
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
        return result, commit, problem

    def _execute_task(
        self, workspace: Workspace, role: str, module: Module, prompt: str, commit: str, attempt: int
    ) -> tuple[TaskResult, str, str | None]:
        task = Task(role=role, module=module.id, prompt=prompt, workdir=workspace.path, env=self._env(module.id))
        result = self.runners.for_role(role).run(task)
        self._log_path(workspace.change_id, module.id, f"{role}-{attempt}").write_text(
            f"{prompt}\n\n--- result ---\n{json.dumps(result.data, indent=2)}\n\n--- output ---\n{result.output}"
        )
        violations = outside_scope(workspace.changes_since(commit), write_scope(role, module.id))
        if violations:
            workspace.reset(commit)
            return (
                result,
                commit,
                f"The {role} changed files outside its write scope (discarded): {', '.join(violations)}",
            )
        if not result.ok:
            workspace.reset(commit)
            return result, commit, f"The {role} task failed: {result.data.get('reason', '')}\n{result.output[-2000:]}"
        if role == "auditor":
            return result, commit, None
        return result, workspace.commit(f"bare: {module.id} {role}"), None

    @staticmethod
    def _write_registration(root: Path, design: Design, state: State, extra: str | None = None) -> None:
        """Retain current features until finalization and expose additions as they are implemented."""
        features = {feature.id: feature for feature in design.current.features}
        for feature in design.target.features:
            if feature.id == extra or state.done(feature.id):
                features[feature.id] = feature
        developing = features[extra].name if extra is not None else None
        source = architecture.entrypoints_source(features.values(), developing=developing)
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
                runner=self.command_runner,
                env=self._process_env(self._env(module or "finalize")),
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

    def _recheck(self, design: Design, state: State) -> None:
        pending = [id for id in design.plan.recheck if not state.done(id)]
        if pending:
            self._emit("phase", phase="recheck")
        for id in pending:
            result = self._check(self.project.root, design, id, "recheck")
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

    def _finalize(self, design: Design, state: State) -> bool:
        self.approvals.verify(design.change_id)
        self._emit("phase", phase="finalize")
        workspace = Workspace(self.project, design.change_id, "finalize")
        root = workspace.create(self.git.head())
        self._link_environment(root)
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
        project.draft_graph_path.replace(project.graph_path)
        workspace.commit(f"bare: finalize {design.change_id}")
        self.git.merge(workspace.branch, f"bare: implement {design.change_id}")
        workspace.remove()
        state.head = self.git.head()
        return True

    # -- environment ------------------------------------------------------------

    def _ensure_environment(self) -> None:
        if self._command(["uv", "sync"], None) != 0:
            raise ToolError("uv sync failed in the application")

    def _link_environment(self, worktree: Path) -> None:
        """Worktrees share the application's virtual environment (synced centrally)."""
        link = worktree / ".venv"
        if not link.exists():
            link.symlink_to(self.project.root / ".venv", target_is_directory=True)

    def _env(self, name: str) -> dict[str, str]:
        return {"TEST_DATABASE_URL": task_database_url(self._test_database_url(), slug(name)), "UV_NO_SYNC": "1"}

    def _test_database_url(self) -> str:
        if url := os.environ.get("TEST_DATABASE_URL"):
            return url
        project = tomllib.loads((self.project.root / "pyproject.toml").read_text()).get("project", {})
        name = str(project.get("name", "app")).replace("-", "_")
        return f"postgresql+psycopg://localhost/{name}_test"

    @staticmethod
    def _process_env(extra: Mapping[str, str]) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
        return {**env, **extra}

    def _command(self, command: list[str], workspace: Workspace | None) -> int:
        cwd = workspace.path if workspace else self.project.root
        env = self._process_env(self._env(workspace.name if workspace else "main"))
        if self.command_runner:
            return self.command_runner(command, cwd, env)
        return checker.run_command(command, cwd, env, out=io.StringIO())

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
        path.write_text(
            json.dumps(
                {
                    "change": state.change,
                    "baseline": state.baseline,
                    "head": state.head,
                    "modules": state.modules,
                },
                indent=2,
            )
        )

    def _report_progress(self, event: Event) -> None:
        if line := render_event(event):
            self._out(line)

    def _emit(self, event: str, **fields: Any) -> None:
        if self._journal is not None:
            self._journal.emit(event, **fields)
