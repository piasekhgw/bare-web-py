"""Deterministic scheduling over an approved file snapshot and isolated module workers."""

import io
import json
import os
import shutil
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from difflib import unified_diff
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

from bare_web_py import architecture, checker, prompts, snapshot
from bare_web_py.approval import Approvals
from bare_web_py.containers import Docker
from bare_web_py.design import Design
from bare_web_py.design import validate as validate_design
from bare_web_py.errors import ApprovalError, ImplementationError, ToolError, ValidationError
from bare_web_py.graph import Module
from bare_web_py.openspec import OpenSpec
from bare_web_py.project import DRAFT_GRAPH_PATH, GRAPH_PATH, Project, validate_change_id
from bare_web_py.runner import CommandRunner, Runners, Task, TaskResult
from bare_web_py.sandbox import Sandbox
from bare_web_py.status import Event, Journal, detail, event_path, render_event
from bare_web_py.workspace import outside_scope, slug, task_database_url, visible_files, write_scope

DONE = "done"
MAX_FEEDBACK = 6000
DATABASE_MODULE = "capabilities/database"
MIGRATION_VERSIONS = Path("app") / DATABASE_MODULE / "migrations" / "versions"
MIGRATION_CHECK = "PostgreSQL upgrade from approved baseline"

# Run with the application's locked dependencies inside the check worker.
CREATE_TEST_DATABASE = """\
from os import environ

from psycopg import connect, sql
from sqlalchemy.engine import make_url

url = make_url(environ["TEST_DATABASE_URL"]).set(drivername="postgresql")
with connect(url.set(database="postgres").render_as_string(hide_password=False), autocommit=True) as db:
    db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))
"""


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
    performed: list[str]


@dataclass(frozen=True)
class Outcome:
    module: str
    status: str  # done | failed | needs_design | blocked
    detail: str = ""


def _module_files(root: Path, module: Module) -> dict[str, str]:
    return {
        f"{directory}/{path}": digest
        for directory in (module.code_dir, module.tests_dir)
        for path, digest in snapshot.manifest(root / directory).items()
    }


def _audit_diff(base: Path, candidate: Path, changed: list[str]) -> str:
    sections = []
    for name in changed:
        before, after = base / name, candidate / name
        old = before.read_bytes() if before.is_file() else b""
        new = after.read_bytes() if after.is_file() else b""
        old_name = f"a/{name}" if before.is_file() else "/dev/null"
        new_name = f"b/{name}" if after.is_file() else "/dev/null"
        if b"\0" not in old + new:
            try:
                lines = list(
                    unified_diff(old.decode().splitlines(), new.decode().splitlines(), old_name, new_name, lineterm="")
                )
                if lines:
                    sections.append("\n".join(lines))
                    continue
            except UnicodeDecodeError:
                pass
        sections.append(f"Changed: {name} (inspect file or metadata)")
    return "\n".join(sections)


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
        profiles = prompts.ProjectProfiles.from_baseline(baseline.root)
        implementation_modules = [id for level in design.plan.levels for id in level] + design.plan.features
        modules = implementation_modules + design.plan.recheck
        self._emit(
            "plan", baseline=state.baseline, modules={id: "done" if state.done(id) else "pending" for id in modules}
        )
        self._emit("phase", phase="prepare")
        combined = run_dir / "combined"
        self._assemble(combined, state, design)
        self.docker = Docker(run_dir, combined, self.project.root) if self.command_runner is None else None
        if self.docker and any(not state.done(id) for id in implementation_modules):
            runners = (self.runners.for_role(role) for role in ("coder", "auditor"))
            if any(isinstance(runner, CommandRunner) and runner.sandboxed for runner in runners):
                Sandbox.check_available()
        with self.docker.session() if self.docker else nullcontext():
            for number, level in enumerate(design.plan.levels):
                if level:
                    self._emit("phase", phase="capabilities", level=number)
                    self._phase(design, state, combined, level, profiles)
            if design.plan.features:
                self._emit("phase", phase="features")
                self._phase(design, state, combined, design.plan.features, profiles)
            self._recheck(design, state, combined)
            self._finalize(design, combined)
        # Keep the per-role diagnostics available after the temporary build is removed.
        for name in ("baseline", "combined", "modules", "tasks", "final", "bootstrap", "venv", "python", "bare-source"):
            shutil.rmtree(run_dir / name, ignore_errors=True)
        (run_dir / "state.json").unlink(missing_ok=True)
        return {
            "change": change_id,
            "plan": design.plan.to_json(),
            "modules": {
                id: {key: state.modules[id][key] for key in ("status", "detail")} for id in sorted(state.modules)
            },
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
        return self._start(change_id, approval.baseline, refresh=True)

    def _start(self, change_id: str, baseline: str, *, refresh: bool = False) -> State:
        previous = self._load_state(change_id)
        run_dir = self._run_dir(change_id)
        base = run_dir / "baseline"
        if not refresh and previous is not None and previous.baseline == baseline and base.is_dir():
            if snapshot.fingerprint(snapshot.manifest(base)) != baseline:
                raise ApprovalError("the approved snapshot changed since it was saved")
            return previous
        files = snapshot.manifest(self.project.root)
        if snapshot.fingerprint(files) != baseline:
            raise ApprovalError(
                "the working files differ from the approved baseline; "
                f"review the change and invoke bare-web-py implement {change_id} again"
            )
        run_dir.mkdir(parents=True, exist_ok=True)
        state = State(change=change_id, baseline=baseline)
        with TemporaryDirectory(dir=run_dir) as directory:
            staged = Path(directory) / "baseline"
            snapshot.copy(self.project.root, staged, files)
            if snapshot.fingerprint(snapshot.manifest(staged)) != baseline:
                raise ApprovalError("working files changed while copying the approved snapshot")
            if previous is not None and previous.modules and base.is_dir():
                state.modules = self._reuse_modules(previous, base, staged, files)
            shutil.rmtree(base, ignore_errors=True)
            staged.rename(base)
        self._save_state(state)
        if reused := [module for module in state.modules if state.done(module)]:
            self._out(f"Reusing audited modules from the previous snapshot: {', '.join(reused)}.")
        return state

    def _reuse_modules(
        self, previous: State, base: Path, staged: Path, files: dict[str, str]
    ) -> dict[str, dict[str, str]]:
        """Compare approved designs only when the application's file inputs are identical."""
        try:
            old_files = snapshot.manifest(base)
        except (OSError, ToolError):
            return {}
        if snapshot.fingerprint(old_files) != previous.baseline:
            return {}

        change_id = previous.change
        change_dir = f"openspec/changes/{change_id}"
        old_project, new_project = Project(base), Project(staged)
        planning_paths = {f"{change_dir}/{name}" for name in ("proposal.md", "design.md", "tasks.md")}
        for project in (old_project, new_project):
            planning_paths.update(
                path.relative_to(project.root).as_posix() for path in (project.graph_path, project.draft_graph_path)
            )
        spec_dirs = ("openspec/specs/", f"{change_dir}/specs/")
        for path in snapshot.changes(old_files, files):
            if path not in planning_paths and not (path.startswith(spec_dirs) and path.endswith("/spec.md")):
                return {}

        try:
            old = validate_design(old_project, self.openspec.at(base), change_id)
        except (ValidationError, ToolError):
            return {}
        new = validate_design(new_project, self.openspec.at(staged), change_id)
        old_modules, new_modules = old.target.modules, new.target.modules
        old_current, new_current = old.current.modules, new.current.modules
        common = set(old.plan.affected) & set(new.plan.affected)
        done = {module for module in common if previous.done(module)}
        changed = {
            module
            for module in old_modules.keys() | new_modules.keys() | old_current.keys() | new_current.keys()
            if (
                old_modules.get(module) != new_modules.get(module)
                or old_current.get(module) != new_current.get(module)
                or old.specs.get(module) != new.specs.get(module)
                or prompts.requirement_deltas(old.deltas, module) != prompts.requirement_deltas(new.deltas, module)
            )
        }
        changed.update(set(old.plan.affected) ^ set(new.plan.affected))
        accepted_root = self._run_dir(change_id) / "modules"
        for module in done - changed:
            try:
                output = _module_files(accepted_root / slug(module), new_modules[module])
            except (OSError, ToolError):
                output = {}
            if not output or snapshot.fingerprint(output) != previous.modules[module].get("output_fingerprint"):
                changed.add(module)

        invalid = changed | new.target.dependents(changed)
        reused = {}
        for module in sorted((common & previous.modules.keys()) - invalid):
            entry = previous.modules[module]
            if entry["status"] in {DONE, "failed"}:
                reused[module] = {key: value for key, value in entry.items() if key != "level_checked"}
        return reused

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

    def _phase(
        self, design: Design, state: State, root: Path, modules: list[str], profiles: prompts.ProjectProfiles
    ) -> None:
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
            outcomes = list(pool.map(partial(self._module, design, root, state, profiles), runnable))
        outcomes += [Outcome(id, "blocked", "a dependency failed") for id in blocked]
        for outcome in outcomes:
            entry = {"status": outcome.status, "detail": outcome.detail}
            if outcome.status == DONE:
                module = design.target.modules[outcome.module]
                run_dir = self._run_dir(design.change_id)
                source = run_dir / "tasks" / slug(outcome.module)
                accepted = run_dir / "modules" / slug(outcome.module)
                snapshot.replace_subtrees(source, accepted, (module.code_dir, module.tests_dir))
                entry["output_fingerprint"] = snapshot.fingerprint(_module_files(accepted, module))
                shutil.rmtree(source, ignore_errors=True)
            state.modules[outcome.module] = entry
            self._emit("module_finished", module=outcome.module, status=outcome.status, detail=detail(outcome.detail))
        if any(outcome.status == DONE for outcome in outcomes):
            for id in modules:
                state.modules[id].pop("level_checked", None)
        self._save_state(state)
        self._assemble(root, state, design)
        failed = [outcome for outcome in outcomes if outcome.status != DONE]
        if failed:
            raise ImplementationError(
                f"{len(failed)} module(s) did not pass; rerun `bare-web-py implement {design.change_id}` to resume",
                details=[f"{outcome.module}: {outcome.status}: {outcome.detail}" for outcome in failed],
                needs_design=any(outcome.status == "needs_design" for outcome in failed),
            )
        for id in modules:
            if state.modules[id].get("level_checked") == "yes":
                continue
            result = self._check(root, design, id, "level-check")
            if not result.passed:
                state.modules[id] = {
                    "status": "failed",
                    "detail": "checks failed after merging: " + ", ".join(result.failed),
                }
                for dependent in design.target.dependents({id}):
                    state.modules.pop(dependent, None)
                self._save_state(state)
                self._emit("module_finished", module=id, status="failed", detail=detail(", ".join(result.failed)))
                raise ImplementationError(f"{id}: checks failed after merging", details=result.failed)
            state.modules[id]["level_checked"] = "yes"
            self._save_state(state)

    # -- one module ----------------------------------------------------------

    def _module(
        self, design: Design, root: Path, state: State, profiles: prompts.ProjectProfiles, module_id: str
    ) -> Outcome:
        module = design.target.modules[module_id]
        workspace = self._run_dir(design.change_id) / "tasks" / slug(module_id)
        try:
            shutil.rmtree(workspace, ignore_errors=True)
            self._project_module(root, workspace, module)
            previous = state.modules.get(module_id, {})
            previous_failure = previous.get("detail") if previous.get("status") == "failed" else None
            deltas = prompts.requirement_deltas(design.deltas, module_id)
            context = prompts.ModuleContext(design.change_id, module, deltas, profiles)
            return self._module_tasks(design, context, root, workspace, previous_failure)
        except Exception as error:
            return Outcome(module_id, "failed", f"{type(error).__name__}: {error}")

    @staticmethod
    def _project_module(root: Path, workspace: Path, module: Module) -> None:
        shared = {
            "AGENTS.md",
            "pyproject.toml",
            "uv.lock",
            ".python-version",
            "alembic.ini",
            GRAPH_PATH.name,
            DRAFT_GRAPH_PATH.name,
        }
        paths = [
            name
            for name in snapshot.manifest(root)
            if name in shared or name.partition("/")[0] in {"app", "tests", "openspec", "static"}
        ]
        snapshot.copy(root, workspace, paths)
        features = (module,) if module.type == "feature" else ()
        developing = module.name if module.type == "feature" else None
        (workspace / "app" / "entrypoints.py").write_text(
            architecture.entrypoints_source(features, developing=developing)
        )

    def _module_tasks(
        self, design: Design, context: prompts.ModuleContext, base: Path, workspace: Path, previous_failure: str | None
    ) -> Outcome:
        module = context.module
        audit_base = base
        original_files = _module_files(workspace, module)
        pending = set(context.deltas)
        accepted: set[str] = set()
        coder_scope = pending.copy()
        impact: list[dict[str, str]] = []
        impact_diff = ""
        approved = design.specs[module.id].scenarios()
        required_scenarios = {
            (delta.requirement.name, scenario.name)
            for delta in design.deltas
            if delta.spec == module.id and delta.operation in {"ADDED", "MODIFIED"} and delta.requirement
            for scenario in delta.requirement.scenarios
        } & approved
        feedback: str | None = None
        findings: dict[str, dict[str, str]] = {}
        audit_attempt = 0
        passed_checks: list[str] | None = None
        with TemporaryDirectory(dir=workspace.parent, prefix="review-") as directory:
            last_audited = Path(directory) / "candidate"
            for attempt in range(1, self.max_attempts + 1):
                if passed_checks is None:
                    prompt = prompts.coder(
                        context,
                        feedback=feedback,
                        findings=findings,
                        names=coder_scope,
                        previous_failure=previous_failure,
                    )
                    result, problem = self._task(workspace, design, "coder", module, prompt, attempt)
                    self._finish_task(module, "coder", attempt, result, problem)
                    if problem:
                        feedback = problem
                        continue
                    if result.status == "needs_design":
                        return Outcome(module.id, "needs_design", str(result.data.get("reason", "")))
                    if result.status != DONE:
                        feedback = f"The coder reported {result.status!r}: {result.data.get('reason', '')}"
                        continue
                    regressions = {key: item for key, item in findings.items() if item["kind"] == "regression"}
                    if regressions:
                        with TemporaryDirectory(dir=directory, prefix="regressions-") as replay:
                            rejected = Path(replay)
                            snapshot.copy(last_audited, rejected, snapshot.manifest(last_audited))
                            snapshot.replace_subtrees(workspace, rejected, (module.tests_dir,))
                            feedback = self._verify_regressions(rejected, module, regressions, result, attempt)
                        if feedback:
                            continue
                    checks = self._check(workspace, design, module.id, f"check-{attempt}")
                    if not checks.passed:
                        feedback = (
                            f"`bare-web-py check {module.id}` failed: {', '.join(checks.failed)}\n{checks.output}"
                        )
                        continue
                    passed_checks = checks.performed
                current_files = _module_files(workspace, module)
                changed_files = snapshot.changes(original_files, current_files)
                required = {pair for pair in required_scenarios if pair[0] in pending}
                patch = workspace / prompts.AUDIT_DIFF
                candidate_diff = _audit_diff(audit_base, workspace, changed_files)
                audit_diff = f"Latest diff:\n{candidate_diff or '(no new code or test changes)'}\n"
                if impact_diff:
                    audit_diff += f"\nPreviously reviewed changes relevant to rechecks:\n{impact_diff}\n"
                patch.write_text(audit_diff, encoding="utf-8")
                try:
                    audit_feedback = None
                    for _ in range(2):
                        audit_attempt = max(attempt, audit_attempt + 1)
                        prompt = prompts.auditor(
                            context,
                            passed_checks=passed_checks,
                            tests=architecture.spec_test_index(workspace, module),
                            changed_files=changed_files,
                            required_scenarios=required,
                            names=pending,
                            accepted=accepted,
                            feedback=audit_feedback,
                            impact=impact,
                            prior_findings=findings,
                        )
                        result, problem = self._task(workspace, design, "auditor", module, prompt, audit_attempt)
                        if problem:
                            self._finish_task(module, "auditor", audit_attempt, result, problem)
                            audit_feedback = problem
                            continue
                        reviewed = self._audit_findings(approved, required, result)
                        recheck = self._audit_rechecks(accepted, result)
                        errors = [value for value in (reviewed, recheck) if isinstance(value, str)]
                        problem = "Invalid audit report. " + "\n".join(errors) if errors else None
                        self._finish_task(module, "auditor", audit_attempt, result, problem)
                        if problem:
                            audit_feedback = (
                                problem
                                + "\nCorrect only the invalid entries without repeating the audit:\n"
                                + json.dumps(result.data)
                            )
                            continue
                        break
                    else:
                        assert audit_feedback is not None
                        return Outcome(module.id, "failed", audit_feedback[:MAX_FEEDBACK])
                finally:
                    patch.unlink(missing_ok=True)
                assert not isinstance(reviewed, str) and not isinstance(recheck, str)
                if result.status == "accepted" and not recheck:
                    return Outcome(module.id, DONE, str(result.data.get("summary", "")))
                for kind, status in (("needs_design", "needs_design"), ("out_of_scope", "failed")):
                    blockers = [
                        f"{item['location']}: {item['message']}" for item in reviewed.values() if item["kind"] == kind
                    ]
                    if blockers:
                        return Outcome(module.id, status, "\n".join(blockers))
                findings = reviewed
                coder_scope = {
                    item["requirement"] for item in findings.values() if "requirement" in item
                } & context.deltas.keys()
                recheck_names = {item["requirement"] for item in recheck}
                accepted.update(pending - coder_scope)
                pending = coder_scope | recheck_names
                accepted.difference_update(pending)
                impact = recheck
                impact_diff = (candidate_diff or impact_diff) if recheck else ""
                feedback = None
                if audit_base != last_audited or changed_files:
                    shutil.rmtree(last_audited, ignore_errors=True)
                    snapshot.copy(workspace, last_audited, snapshot.manifest(workspace))
                    audit_base = last_audited
                    original_files = current_files
                if findings:
                    passed_checks = None
        detail = (
            feedback
            or (
                "Audit rejected the candidate: " + json.dumps(findings)
                if findings
                else "Outstanding requirement rechecks: " + ", ".join(sorted(pending))
            )
        )
        return Outcome(module.id, "failed", detail[:MAX_FEEDBACK])

    @staticmethod
    def _audit_findings(
        approved: set[tuple[str, str]], required: set[tuple[str, str]], result: TaskResult
    ) -> dict[str, dict[str, str]] | str:
        items = result.data.get("findings")
        requirements = result.data.get("requirements")
        if not isinstance(items, list) or not isinstance(requirements, list):
            return "Provide requirements and findings arrays."
        terminal = any(
            isinstance(item, dict) and item.get("kind") in ("needs_design", "out_of_scope") for item in items
        )
        seen: set[tuple[str, str]] = set()
        unresolved: set[tuple[str, str]] = set()
        for row in requirements:
            if not isinstance(row, dict):
                return "Each scenario result must be an object."
            name, scenario, status = row.get("requirement"), row.get("scenario"), row.get("status")
            if (
                not isinstance(name, str)
                or not isinstance(scenario, str)
                or status not in ("met", "not_met", "no_evidence")
            ):
                return "Each result needs an approved requirement and scenario name and a valid status."
            pair = (name, scenario)
            if pair not in required or pair in seen:
                return f"Scenario outside this audit or reported twice: {name} / {scenario}."
            seen.add(pair)
            if status != "met":
                unresolved.add(pair)
            elif (
                not isinstance(refs := row.get("evidence"), list)
                or not refs
                or any(not isinstance(ref, str) or not ref.strip() for ref in refs)
            ):
                return f"Missing evidence for {name} / {scenario}."
        if not terminal and (missing := required - seen):
            return "Missing changed scenarios: " + ", ".join(f"{req} / {case}" for req, case in sorted(missing))
        if result.status == "accepted":
            if items or unresolved:
                return "An accepted report cannot have unresolved findings or scenarios."
            return {}
        if result.status != "rejected" or not items:
            return "Provide an accepted verdict or a rejected verdict with at least one finding."
        findings: dict[str, dict[str, str]] = {}
        for item in items:
            fields = ("id", "kind", "location", "message")
            if not isinstance(item, dict) or any(
                not isinstance(item.get(key), str) or not item[key].strip() for key in fields
            ):
                return "Each finding needs a nonempty ID, kind, location and message."
            kind = item["kind"]
            if item["id"] in findings or kind not in {
                "regression",
                "test_defect",
                "out_of_spec",
                "needs_design",
                "out_of_scope",
            }:
                return f"Finding {item['id']} has a duplicate ID or unknown kind {kind!r}."
            if kind in {"regression", "test_defect", "out_of_spec"}:
                fields += ("expected", "observed")
            if kind in {"regression", "out_of_spec"}:
                fields += ("reproduction",)
            if kind in {"regression", "test_defect"}:
                fields += ("requirement", "scenario")
            elif kind == "out_of_spec" and "requirement" in item:
                fields += ("requirement",)
            missing_fields = [key for key in fields if not isinstance(item.get(key), str) or not item[key].strip()]
            if missing_fields:
                return f"Finding {item['id']} is missing: " + ", ".join(missing_fields)
            if kind in {"regression", "test_defect"}:
                pair = (item["requirement"], item["scenario"])
                if pair not in approved:
                    return f"Finding {item['id']} names an unknown scenario: {pair[0]} / {pair[1]}."
                unresolved.discard(pair)
            findings[item["id"]] = {key: item[key] for key in fields}
        if unresolved and not any(item["kind"] in {"needs_design", "out_of_scope"} for item in findings.values()):
            pairs = ", ".join(f"{req} / {case}" for req, case in sorted(unresolved))
            return "Unresolved scenarios without findings: " + pairs
        return findings

    @staticmethod
    def _audit_rechecks(accepted: set[str], result: TaskResult) -> list[dict[str, str]] | str:
        items = result.data.get("recheck", [])
        if not isinstance(items, list):
            return "Provide recheck as an array."
        seen: set[str] = set()
        recheck: list[dict[str, str]] = []
        for item in items:
            fields = ("requirement", "location", "reason")
            if not isinstance(item, dict) or any(
                not isinstance(item.get(key), str) or not item[key].strip() for key in fields
            ):
                return "Each recheck needs a requirement name, location and reason."
            name = item["requirement"]
            if name not in accepted:
                if not accepted:
                    return f"Remove recheck entry {name!r}. Return an empty recheck array."
                allowed = ", ".join(sorted(accepted))
                return f"Remove recheck entry {name!r}. Eligible requirements: {allowed}."
            if name in seen:
                return f"Remove the duplicate recheck entry {name!r}."
            seen.add(name)
            recheck.append({key: item[key] for key in fields})
        return recheck

    def _verify_regressions(
        self, workspace: Path, module: Module, findings: dict[str, dict[str, str]], result: TaskResult, attempt: int
    ) -> str | None:
        nodes = result.data.get("regressions")
        if result.status != DONE or not isinstance(nodes, dict) or nodes.keys() != findings.keys():
            return "Provide one pytest node ID for each behavioral regression in the regressions object."
        verified: dict[str, str] = {}
        for finding in findings:
            node = nodes[finding]
            if not isinstance(node, str):
                return f"{finding}: pytest node ID must be a string."
            filename, separator, test = node.partition("::")
            path = Path(filename)
            if (
                not separator
                or not test
                or path.suffix != ".py"
                or outside_scope([filename], (f"{module.tests_dir}/",))
                or not (workspace / path).is_file()
            ):
                return f"{finding}: expected a pytest test node inside {module.tests_dir}."
            approved = (findings[finding]["requirement"], findings[finding]["scenario"])
            function = test.split("[", 1)[0].rsplit("::", 1)[-1]
            try:
                markers = architecture.spec_markers(workspace / path)
            except SyntaxError:
                return f"{finding}: syntax error in {filename}."
            if not any(name == function and marker == approved for _, name, marker in markers):
                return f"{finding}: {node} needs the spec marker for {approved[0]} / {approved[1]}."
            verified[finding] = node
        if len(set(verified.values())) != len(verified):
            return "Provide a distinct failing test node for each behavioral regression."
        for node in verified.values():
            output = io.StringIO()
            status = self._command(
                ["uv", "run", "pytest", node, "-m", "spec", "-q", "-p", "no:cacheprovider"],
                workspace,
                f"{module.id}/regressions-{attempt}",
                out=output,
            )
            if status != 1 or not any(
                line == f"FAILED {node}" or line.startswith(f"FAILED {node} - ")
                for line in output.getvalue().splitlines()
            ):
                summary = output.getvalue()[-2000:]
                return f"{node} must fail as an executed spec test on the rejected code.\n{summary}"
        return None

    def _task(
        self, workspace: Path, design: Design, role: str, module: Module, prompt: str, attempt: int
    ) -> tuple[TaskResult, str | None]:
        fields = self._task_fields(module, role, attempt)
        self._emit("task_started", **fields, status="running")
        try:
            # Keep a complete candidate for central checks. Only the filtered copy reaches a runner.
            files = visible_files(snapshot.manifest(workspace), design.target, module.id)
            with TemporaryDirectory(dir=workspace.parent, prefix="agent-") as directory:
                projected = Path(directory)
                snapshot.copy(workspace, projected, files)
                result, problem = self._execute_task(projected, design.change_id, role, module, prompt, attempt)
                if problem is None:
                    snapshot.replace_subtrees(projected, workspace, write_scope(role, module.id))
                return result, problem
        except Exception as error:
            self._emit("task_finished", **fields, status="failed", detail=detail(str(error)))
            raise

    def _task_fields(self, module: Module, role: str, attempt: int) -> dict[str, Any]:
        fields: dict[str, Any] = {"module": module.id, "role": role, "attempt": attempt}
        runner = self.runners.for_role(role)
        if isinstance(runner, CommandRunner):
            fields.update(runner.task_metadata())
        return fields

    def _finish_task(self, module: Module, role: str, attempt: int, result: TaskResult, problem: str | None) -> None:
        message = problem or result.data.get("reason") or result.data.get("summary") or ""
        if not problem and result.status == "rejected":
            findings = result.data.get("findings")
            if isinstance(findings, list) and findings and isinstance(findings[0], dict):
                message = findings[0].get("message") or message
        self._emit(
            "task_finished",
            **self._task_fields(module, role, attempt),
            **result.metrics,
            status="failed" if problem else detail(result.status),
            detail=detail(str(message)),
        )

    def _execute_task(
        self, workspace: Path, change: str, role: str, module: Module, prompt: str, attempt: int
    ) -> tuple[TaskResult, str | None]:
        before = snapshot.manifest(workspace)
        shutil.rmtree(workspace / ".bare", ignore_errors=True)
        scopes = write_scope(role, module.id)
        runner = self.runners.for_role(role)
        env = self._env(module.id) if self.docker is None else {}

        def execute(command: list[str], input: str | None, timeout: int):
            assert self.docker is not None
            if isinstance(runner, CommandRunner) and runner.sandboxed:
                sandbox = Sandbox(self.docker.package_mount)
                return sandbox.agent(command, workspace, scopes, module=module.id, input=input, timeout=timeout)
            return self.docker.agent(command, workspace, self._env(module.id), scopes, input=input, timeout=timeout)

        task = Task(
            role=role,
            module=module.id,
            prompt=prompt,
            workdir=workspace,
            env=env,
            execute=execute if self.docker is not None else None,
        )
        result = runner.run(task)
        self._log_path(change, module.id, f"{role}-{attempt}").write_text(
            f"{prompt}\n\n--- result ---\n{json.dumps(result.data, indent=2)}"
            f"\n\n--- output ---\n{result.output}\n\n--- model usage ---\n{json.dumps(result.metrics, indent=2)}"
        )
        violations = outside_scope(snapshot.changes(before, snapshot.manifest(workspace)), scopes)
        if violations:
            return result, f"The {role} changed files outside its write scope (discarded): {', '.join(violations)}"
        if not result.ok:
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
        scope = module or "finalize"
        # A candidate can change a migration without changing its revision ID.
        database_scope = f"{scope}/{stage}"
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
                runner=lambda command, cwd, _: self._command(command, cwd, database_scope, out=buffer),
            )
            failed = list(result.failed)
            performed = list(result.performed)
            candidate_database_check = module == DATABASE_MODULE and stage.startswith("check-")
            final_database_check = (
                module is None and DATABASE_MODULE in design.plan.affected and DATABASE_MODULE in design.target.modules
            )
            if candidate_database_check or final_database_check:
                migration_passed = self._check_migration_upgrade(root, design, database_scope, buffer)
                if migration_passed is not None:
                    performed.append(MIGRATION_CHECK)
                    if not migration_passed:
                        failed.append(MIGRATION_CHECK)
            self._log_path(design.change_id, scope, stage).write_text(buffer.getvalue())
        except Exception as error:
            self._emit("check_finished", **fields, status="failed", detail=detail(str(error)))
            raise
        self._emit(
            "check_finished",
            **fields,
            status="failed" if failed else "passed",
            detail=detail(", ".join(failed)),
        )
        return CheckOutput(not failed, failed, checker.failure_feedback(failed, buffer.getvalue()), performed)

    def _check_migration_upgrade(self, root: Path, design: Design, scope: str, out: io.StringIO) -> bool | None:
        baseline = self._run_dir(design.change_id) / "baseline"
        baseline_config = baseline / "alembic.ini"
        candidate_config = root / "alembic.ini"
        if not baseline_config.is_file() and not candidate_config.is_file():
            return None

        print(f"==> {MIGRATION_CHECK}", file=out)
        if not candidate_config.is_file():
            print("  Candidate is missing alembic.ini.", file=out)
            return False

        for revision in sorted((baseline / MIGRATION_VERSIONS).glob("*.py")):
            relative = revision.relative_to(baseline)
            candidate = root / relative
            if not candidate.is_file() or candidate.read_bytes() != revision.read_bytes():
                print(f"  Approved migration was changed or removed: {relative}", file=out)
                return False

        database = f"{scope}/migration"
        steps = [("create an empty test database", ["uv", "run", "python", "-c", CREATE_TEST_DATABASE], root)]
        upgrade = ["uv", "run", "alembic", "upgrade", "head"]
        if baseline_config.is_file():
            steps.append(("apply approved baseline", upgrade, baseline))
        steps.append(("upgrade to candidate head", upgrade, root))
        for label, command, cwd in steps:
            print(f"  {label}", file=out)
            if self._command(command, cwd, database, out=out):
                print(f"  Failed to {label}.", file=out)
                return False
        return True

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
