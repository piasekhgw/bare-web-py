import json
import shutil

import pytest
from conftest import ABOUT, FakeOpenSpec, approve

from bare_web_py.approval import Approvals
from bare_web_py.errors import ApprovalError, ImplementationError, ToolError
from bare_web_py.git import Git
from bare_web_py.graph import load
from bare_web_py.project import Project
from bare_web_py.runner import FakeRunner, Runners
from bare_web_py.scheduler import Implementation
from bare_web_py.status import event_path, snapshot

MODULES = ("capabilities/greeting", "features/about")


def copy_fixture(role, task):
    kind = "tests" if role == "tester" else "app"
    source = ABOUT / role / kind / task.module
    shutil.copytree(source, task.workdir / kind / task.module, dirs_exist_ok=True)


def audit_results(task, statuses=None):
    heading = "Scenarios updated by the approved spec delta. An acceptance must provide evidence for each:\n"
    section = task.prompt.partition(heading)[2].partition("\n\n")[0]
    results = []
    for line in section.splitlines():
        requirement, scenario = line.removeprefix("- ").split(" / ", 1)
        status = (statuses or {}).get((requirement, scenario), "met")
        results.append({"requirement": requirement, "scenario": scenario, "status": status, "evidence": ["spec test"]})
    return results


def good(task):
    if task.role == "auditor":
        return {"verdict": "accepted", "requirements": audit_results(task), "findings": [], "summary": "ok"}
    copy_fixture("tester", task)
    copy_fixture("coder", task)
    return {"status": "done", "summary": f"{task.role} done"}


class Commands:
    """Fake `uv run ...` commands: spec tests fail while the module's code is missing."""

    def __init__(self):
        self.calls = []

    def __call__(self, command, cwd, env):
        self.calls.append((command, cwd, env))
        if command[2:3] == ["pytest"] and "-m" in command and not any(arg.startswith("--cov") for arg in command):
            module = command[3].removeprefix("tests/")
            return 0 if (cwd / "app" / module / "__init__.py").is_file() else 1
        return 0


def implementation(root, handler, *, commands=None, max_attempts=3, openspec=None, out=lambda _: None):
    runner = FakeRunner(handler)
    implementation = Implementation(
        Project(root),
        openspec=openspec or FakeOpenSpec(root),
        runners=Runners(implementer=runner, auditor=runner),
        approvals=Approvals(Project(root)),
        command_runner=commands or Commands(),
        out=out,
        max_attempts=max_attempts,
        jobs=2,
    )
    return implementation, runner


def roles(runner):
    return [(task.module, task.role) for task in runner.tasks]


def test_implements_levels_then_features_and_finalizes(about_project):
    fixtures = about_project / "tests" / "conftest.py"
    fixtures.write_text(
        fixtures.read_text() + '\n\n@pytest.fixture(name="project_fixture")\ndef custom_fixture():\n    return 42\n'
    )
    graph_path = Project(about_project).draft_graph_path
    graph = load(graph_path)
    greeting = graph.modules["capabilities/greeting"]
    greeting.dependencies.append("security")
    graph_path.write_text(graph.dumps())
    approve(about_project)
    draft = (about_project / "app/dependencies.draft.json").read_bytes()
    openspec = FakeOpenSpec(about_project)

    class FullProjectChecks(Commands):
        def __call__(self, command, cwd, env):
            assert (cwd / "app/features/home").is_dir()
            assert (cwd / "app/capabilities/database").is_dir()
            return super().__call__(command, cwd, env)

    commands = FullProjectChecks()
    progress = []
    registrations = {}

    def handle(task):
        registrations.setdefault(task.module, (task.workdir / "app" / "entrypoints.py").read_text())
        for tree in ("app", "tests"):
            root = task.workdir / tree
            assert not (root / "features/home").exists()
            assert not (root / "capabilities/mail").exists()
            assert not (root / "capabilities/database").exists()
            assert (root / "capabilities/security").is_dir()  # Transitive for about.
            assert (root / "capabilities/ui").is_dir() == (task.module == "features/about")
            if task.module == "features/about":
                assert (root / "capabilities/greeting").is_dir()
        assert progress[-1] == f"  {task.module} / {task.role} (attempt 1): running"
        if task.role == "auditor":
            diff = (task.workdir / ".bare-audit.diff").read_text()
            assert f"+++ b/app/{task.module}/" in diff
            assert f"+++ b/tests/{task.module}/" in diff
        return good(task)

    implement, runner = implementation(about_project, handle, commands=commands, openspec=openspec, out=progress.append)

    result = implement.run("add-about")

    assert roles(runner) == [
        ("capabilities/greeting", "coder"),
        ("capabilities/greeting", "auditor"),
        ("features/about", "coder"),
        ("features/about", "auditor"),
    ]
    assert result["archived"] is True
    profiles = {}
    for role in ("coder", "auditor"):
        first, second = (task.prompt for task in runner.tasks if task.role == role)
        prefix, _, assignment = first.partition("You work on module")
        assert prefix and "capabilities/greeting" in assignment
        assert second.startswith(prefix + "You work on module `features/about`")
        profiles[role] = prefix
    assert len(set(profiles.values())) == 2
    assert "project_fixture" in profiles["coder"]
    assert "custom_fixture" not in profiles["coder"]
    for task in (task for task in runner.tasks if task.role == "auditor"):
        assert "- architecture and traceability: passed" in task.prompt
        assert "- spec tests, branch coverage: passed" in task.prompt
        assert "- module tests: passed" in task.prompt
        assert "PostgreSQL upgrade from approved baseline: passed" not in task.prompt
        assert "Run targeted checks" in task.prompt
        assert "uv run bare-web-py check" not in task.prompt
    assert progress[-1] == "Implemented and archived add-about."
    assert '"about"' not in registrations["capabilities/greeting"]
    assert 'developing="about"' in registrations["features/about"]
    assert openspec.archived == ["add-about"]
    root = about_project
    assert (root / "app" / "capabilities" / "greeting" / "__init__.py").is_file()
    assert (root / "tests" / "features" / "about" / "test_about.py").is_file()
    registration = (root / "app" / "entrypoints.py").read_text()
    assert '"about"' in registration
    assert "developing=" not in registration
    for task in runner.tasks[-2:]:
        assert "About page" in task.prompt
        assert "Greeting text" not in task.prompt
        assert "Subresource Integrity" not in task.prompt
        assert "Approved requirement delta:" in task.prompt
        assert "STARTTLS" not in task.prompt
    assert "features/about" in load(root / "app/dependencies.json").modules
    assert (root / "app/dependencies.json").read_bytes() == draft
    assert not (root / "app/dependencies.draft.json").exists()
    assert not list((root / "openspec").rglob("dependencies*.json"))
    assert (root / "openspec" / "specs" / "features" / "about" / "spec.md").is_file()
    assert not (root / "openspec" / "changes" / "add-about").exists()
    git = Git(root)
    assert not git.is_clean()
    assert "bare/" not in git.run("branch", "--list")
    assert not list((root / ".bare" / "worktrees" / "add-about").glob("*"))
    databases = {env["TEST_DATABASE_URL"] for _, _, env in commands.calls}
    assert "postgresql+psycopg://localhost/acme_test_capabilities_greeting_check_1" in databases
    assert "postgresql+psycopg://localhost/acme_test_features_about_check_1" in databases


def test_promotes_a_legacy_graph_into_app(about_project):
    project = Project(about_project)
    for path in (project.graph_path, project.draft_graph_path):
        path.rename(about_project / path.name)
    expected = project.draft_graph_path.read_bytes()
    approve(about_project)

    def handle(task):
        projected = Project(task.workdir)
        assert projected.graph_path.read_bytes() == project.graph_path.read_bytes()
        assert projected.draft_graph_path.read_bytes() == expected
        return good(task)

    implement, _ = implementation(about_project, handle)

    assert implement.run("add-about")["archived"]
    assert (about_project / "app/dependencies.json").read_bytes() == expected
    assert not (about_project / "dependencies.json").exists()
    assert not (about_project / "dependencies.draft.json").exists()
    assert not (about_project / "app/dependencies.draft.json").exists()


def test_requires_approval(about_project):
    implement, runner = implementation(about_project, good)

    with pytest.raises(ApprovalError, match="not approved"):
        implement.run("add-about")
    assert runner.tasks == []


def test_removed_feature_disappears_from_the_final_registry(about_project):
    project = Project(about_project)
    target_path = project.draft_graph_path
    target = load(target_path)
    target.features[:] = [feature for feature in target.features if feature.name != "home"]
    target_path.write_text(target.dumps())
    spec = project.change_dir("add-about") / "specs/features/home/spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("## REMOVED Requirements\n\n### Requirement: Home page\n**Reason**: Retired.\n")
    Git(about_project).commit_all("Also remove home")
    approve(about_project)

    implement, _ = implementation(about_project, good)
    result = implement.run("add-about")

    assert result["archived"]
    assert result["plan"]["removed"] == ["features/home"]
    assert '"home"' not in (about_project / "app/entrypoints.py").read_text()
    assert not (about_project / "app/features/home").exists()


def test_requires_the_approved_baseline(about_project):
    approve(about_project)
    (about_project / "README.md").write_text("later\n")
    Git(about_project).commit_all("Later commit")
    implement, _ = implementation(about_project, good)

    with pytest.raises(ApprovalError, match="differ from the approved baseline"):
        implement.run("add-about")


def test_discards_writes_outside_the_write_scope(about_project):
    approve(about_project)
    attempts = []

    def handler(task):
        if task.role == "coder" and task.module == "capabilities/greeting" and not attempts:
            attempts.append(task)
            (task.workdir / "app" / "main.py").write_text("hacked\n")
        return good(task)

    implement, runner = implementation(about_project, handler)
    implement.run("add-about")

    assert "hacked" not in (about_project / "app" / "main.py").read_text()
    retry = [task for task in runner.tasks if task.module == "capabilities/greeting" and task.role == "coder"][1]
    assert "outside its write scope (discarded): app/main.py" in retry.prompt


def test_audit_test_defects_go_back_to_the_coder(about_project):
    approve(about_project)
    reported = []

    def handler(task):
        if task.role == "auditor" and task.module == "capabilities/greeting" and not reported:
            reported.append(task)
            return {
                "verdict": "rejected",
                "requirements": audit_results(task, {("Greeting text", "Named visitor"): "no_evidence"}),
                "findings": [
                    {
                        "id": "F1",
                        "kind": "test_defect",
                        "requirement": "Greeting text",
                        "scenario": "Named visitor",
                        "location": "tests/capabilities/greeting/test_greeting.py:1",
                        "message": "test expects the wrong text",
                        "expected": "exact greeting",
                        "observed": "checks prefix",
                    }
                ],
            }
        return good(task)

    implement, runner = implementation(about_project, handler)
    implement.run("add-about")

    greeting = [task for task in runner.tasks if task.module == "capabilities/greeting"]
    assert [task.role for task in greeting] == ["coder", "auditor", "coder", "auditor"]
    assert "test expects the wrong text" in greeting[2].prompt


@pytest.mark.parametrize("reproduced", [True, False])
def test_audit_rejection_requires_a_failing_test_on_the_rejected_code(about_project, monkeypatch, reproduced):
    approve(about_project)
    verdicts = []
    regression_scopes = []
    node = "tests/capabilities/greeting/test_greeting.py::test_named_visitor"

    def handler(task):
        if task.module != "capabilities/greeting":
            return good(task)
        if task.role == "coder" and verdicts:
            assert "trims too much" in task.prompt
            assert "preserve internal whitespace" in task.prompt
            assert "#### Scenario: Named visitor" in task.prompt
            assert "#### Scenario: Blank name" in task.prompt
            assert "verified verified" not in task.prompt
            code = task.workdir / "app/capabilities/greeting/__init__.py"
            code.write_text(code.read_text() + "\n# repaired candidate\n")
            test = task.workdir / node.split("::", 1)[0]
            test.write_text(test.read_text() + "\n# regression assertion\n")
            return {"status": "done", "regressions": {"F1": node}}
        if task.role == "auditor" and not verdicts:
            verdicts.append(task)
            return {
                "verdict": "rejected",
                "requirements": audit_results(task, {("Greeting text", "Named visitor"): "not_met"}),
                "findings": [
                    {
                        "id": "F1",
                        "kind": "regression",
                        "location": "app/capabilities/greeting/__init__.py:1",
                        "message": "trims too much",
                        "requirement": "Greeting text",
                        "scenario": "Named visitor",
                        "reproduction": "Greet a name with a space",
                        "expected": "preserve internal whitespace",
                        "observed": "whitespace removed",
                    }
                ],
            }
        return good(task)

    implement, runner = implementation(about_project, handler)
    command = implement._command

    def run(args, cwd, name, *, out=None):
        if node in args:
            regression_scopes.append(name)
            assert "repaired candidate" not in (cwd / "app/capabilities/greeting/__init__.py").read_text()
            assert "regression assertion" in (cwd / node.split("::", 1)[0]).read_text()
            assert out is not None
            if reproduced:
                out.write(f"FAILED {node} - AssertionError: whitespace removed\n")
                return 1
            out.write(f"ERROR {node} - fixture failed\n")
            return 1
        return command(args, cwd, name, out=out)

    monkeypatch.setattr(implement, "_command", run)
    if not reproduced:
        with pytest.raises(ImplementationError) as caught:
            implement.run("add-about")
        assert "must fail as an executed spec test" in caught.value.details[0]
        assert roles(runner).count(("capabilities/greeting", "auditor")) == 1
        assert regression_scopes == ["capabilities/greeting/regressions-2", "capabilities/greeting/regressions-3"]
        return
    implement.run("add-about")

    assert regression_scopes == ["capabilities/greeting/regressions-2"]
    greeting = [task for task in runner.tasks if task.module == "capabilities/greeting"]
    assert [task.role for task in greeting] == ["coder", "auditor", "coder", "auditor"]
    retry = greeting[2].prompt
    assert "trims too much" in retry
    assert "preserve internal whitespace" in retry
    assert "whitespace removed" in retry
    assert "uv run bare-web-py check" not in retry
    assert "#### Scenario: Blank name" in retry
    audit = greeting[3].prompt
    assert "#### Scenario: Blank name" in audit
    assert "(test_named_visitor)" in audit
    assert "- app/capabilities/greeting/__init__.py" in audit
    assert "- spec tests, branch coverage: passed" in audit
    path = event_path(Project(about_project), "add-about")
    auditor_events = [
        event
        for line in path.read_text().splitlines()
        if (event := json.loads(line))["event"] == "task_finished"
        and event["module"] == "capabilities/greeting"
        and event["role"] == "auditor"
    ]
    assert [(event["attempt"], event["status"], event["detail"]) for event in auditor_events] == [
        (1, "rejected", "trims too much"),
        (2, "accepted", "ok"),
    ]


def test_accepted_delta_returns_only_when_auditor_requests_recheck(about_project):
    module = "capabilities/greeting"
    path = about_project / f"openspec/changes/add-about/specs/{module}/spec.md"
    path.write_text(
        path.read_text()
        + "\n### Requirement: Output type\nGreeting MUST be text.\n"
        + "\n#### Scenario: Output is text\n- **THEN** the result is a string\n"
    )
    approve(about_project)
    stages = []

    def handle(task):
        if task.module != module:
            return good(task)
        stages.append(task.role)
        step = len(stages)
        tests = task.workdir / f"tests/{module}/test_greeting.py"
        if step == 1:
            result = good(task)
            tests.write_text(
                tests.read_text()
                + '\n@pytest.mark.spec("Output type", "Output is text")\n'
                + 'def test_output_type():\n    assert isinstance(greeting("Ada"), str)\n'
            )
            return result
        if step == 2:
            assert "### Requirement: Output type" in task.prompt
            return {
                "verdict": "rejected",
                "requirements": audit_results(task, {("Greeting text", "Named visitor"): "no_evidence"}),
                "findings": [
                    {
                        "id": "F1",
                        "kind": "test_defect",
                        "requirement": "Greeting text",
                        "scenario": "Named visitor",
                        "location": f"tests/{module}/test_greeting.py:6",
                        "message": "add an exact assertion",
                        "expected": "full text",
                        "observed": "partial assertion",
                    }
                ],
            }
        if step == 3:
            assert "### Requirement: Greeting text" in task.prompt
            assert "Output type" not in task.prompt
            tests.write_text(tests.read_text() + "\n# Updated assertion\n")
            return {"status": "done"}
        diff = (task.workdir / ".bare-audit.diff").read_text()
        assert "+def test_output_type" not in diff
        if step == 4:
            assert "+# Updated assertion" in diff
            assert "Previously reviewed changes relevant to rechecks:" not in diff
            assert "### Requirement: Output type" not in task.prompt
            assert "Previously accepted requirement names: Output type" in task.prompt
            return {
                **good(task),
                "recheck": [
                    {
                        "requirement": "Output type",
                        "location": f"tests/{module}/test_greeting.py:6",
                        "reason": "The repair affects the shared test setup.",
                    }
                ],
            }
        assert "### Requirement: Output type" in task.prompt
        assert "### Requirement: Greeting text" not in task.prompt
        assert "Previously accepted requirement names: Greeting text" in task.prompt
        assert "The repair affects the shared test setup." in task.prompt
        assert "Files changed in the latest diff (code and tests):\n(none)" in task.prompt
        latest, _, context = diff.partition("Previously reviewed changes relevant to rechecks:")
        assert latest.strip() == "Latest diff:\n(no new code or test changes)"
        assert "+# Updated assertion" in context
        return good(task)

    implement, _ = implementation(about_project, handle)
    assert implement.run("add-about")["archived"]
    assert stages == ["coder", "auditor", "coder", "auditor", "auditor"]


def test_coder_retry_gets_pytest_summary_and_full_checks_still_run(about_project, monkeypatch):
    approve(about_project)
    module = "capabilities/greeting"
    node = "tests/capabilities/greeting/test_greeting.py::test_named_visitor[Ada]"
    implement, runner = implementation(about_project, good)
    command = implement._command
    failed_checks = []

    def run(args, cwd, name, *, out=None):
        if name == f"{module}/check-1" and args[2:4] == ["pytest", f"tests/{module}"]:
            assert out is not None
            failed_checks.append(args)
            out.write("Long traceback for the failed test\n")
            out.write("E   AssertionError: expected Ada, got Grace\n")
            out.write(f"FAILED {node}\n")
            return 1
        return command(args, cwd, name, out=out)

    monkeypatch.setattr(implement, "_command", run)
    implement.run("add-about")

    assert len(failed_checks) == 2
    _, retry = (task for task in runner.tasks if task.module == module and task.role == "coder")
    assert retry.prompt.count(node) == 1
    assert "expected Ada, got Grace" in retry.prompt
    assert "Long traceback" not in retry.prompt
    assert "Effective approved spec of" not in retry.prompt
    assert "#### Scenario: Named visitor" in retry.prompt


def test_candidate_checks_apply_changed_migration_to_fresh_database(about_project):
    approve(about_project)
    module = "capabilities/greeting"
    migration = "app/capabilities/greeting/migration.sql"
    candidates = iter(["varchar", "text"])
    applied_revisions = {}
    check_databases = []

    def handler(task):
        result = good(task)
        if task.module == module and task.role == "coder":
            (task.workdir / migration).write_text(next(candidates))
        return result

    def run(command, cwd, env):
        if command[2:4] == ["pytest", f"tests/{module}"] and "-p" in command and cwd.parent.name == "tasks":
            database = env["TEST_DATABASE_URL"]
            # Alembic applies a revision once per database, even if its file changes.
            applied_type = applied_revisions.setdefault(database, (cwd / migration).read_text())
            check_databases.append(database)
            return int(applied_type != "text")
        return commands(command, cwd, env)

    commands = Commands()
    implement, _ = implementation(about_project, handler, commands=run, max_attempts=2)

    assert implement.run("add-about")["archived"]
    first_spec_check, first_module_check, second_spec_check, second_module_check = check_databases
    assert first_spec_check == first_module_check
    assert second_spec_check == second_module_check
    assert first_spec_check != second_spec_check


@pytest.mark.parametrize("rewrite_baseline", [False, True])
def test_scheduler_checks_postgresql_upgrade_from_approved_snapshot(about_project, rewrite_baseline):
    module = "capabilities/database"
    versions = f"app/{module}/migrations/versions"
    baseline_revision = f"{versions}/20200101000000_create_set_updated_at_function.py"
    next_revision = f"{versions}/20260101000000_add_table.py"
    spec = (about_project / f"openspec/specs/{module}/spec.md").read_text()
    migrations = spec.split("### Requirement: Migrations", 1)[1].split("### Requirement:", 1)[0]
    delta = about_project / f"openspec/changes/add-about/specs/{module}/spec.md"
    delta.parent.mkdir(parents=True)
    delta.write_text("## MODIFIED Requirements\n\n### Requirement: Migrations" + migrations)
    approve(about_project)

    attempts = iter([1, 2])
    commands = Commands()
    migration_calls = []

    def handler(task):
        if task.module != module:
            return good(task)
        if task.role == "coder":
            assert "Keep existing generic database tests" in task.prompt
            if rewrite_baseline:
                (task.workdir / baseline_revision).write_text("# changed existing revision\n")
            else:
                (task.workdir / next_revision).write_text(f"# candidate {next(attempts)}\n")
            return {"status": "done"}
        return good(task)

    def run(command, cwd, env):
        if command[2:4] == ["python", "-c"]:
            assert "CREATE DATABASE" in command[4]
            migration_calls.append(("create", cwd.name, env["TEST_DATABASE_URL"]))
        if command[2:3] == ["alembic"]:
            assert command[3:] == ["upgrade", "head"]
            migration_calls.append(("upgrade", cwd.name, env["TEST_DATABASE_URL"]))
            if cwd.name == "baseline":
                assert not (cwd / next_revision).exists()
            elif (cwd / next_revision).read_text() == "# candidate 1\n":
                return 1
        return commands(command, cwd, env)

    implement, runner = implementation(about_project, handler, commands=run, max_attempts=2)
    if rewrite_baseline:
        with pytest.raises(ImplementationError, match="did not pass") as caught:
            implement.run("add-about")
        assert "Approved migration was changed or removed" in caught.value.details[0]
        assert not migration_calls
        assert (module, "auditor") not in roles(runner)
        return

    assert implement.run("add-about")["archived"]
    assert roles(runner).count((module, "coder")) == 2
    (audit,) = (task for task in runner.tasks if task.module == module and task.role == "auditor")
    assert "- PostgreSQL upgrade from approved baseline: passed" in audit.prompt
    assert [(action, workspace) for action, workspace, _ in migration_calls] == [
        ("create", "capabilities-database"),
        ("upgrade", "baseline"),
        ("upgrade", "capabilities-database"),
        ("create", "capabilities-database"),
        ("upgrade", "baseline"),
        ("upgrade", "capabilities-database"),
        ("create", "final"),
        ("upgrade", "baseline"),
        ("upgrade", "final"),
    ]
    for index in (0, 3, 6):
        assert len({database for _, _, database in migration_calls[index : index + 3]}) == 1
    assert len({migration_calls[index][2] for index in (0, 3, 6)}) == 3


@pytest.mark.parametrize(
    ("problem", "expected_error"),
    [
        ("missing scenarios", "Missing changed scenarios:"),
        ("unaccepted requirement", "Remove recheck entry 'Existing requirement'."),
        ("wrong field", "Each recheck needs a requirement name, location and reason."),
    ],
)
def test_invalid_audit_report_retries_only_auditor(about_project, problem, expected_error):
    approve(about_project)
    audits = []
    progress = []

    def handler(task):
        if task.role == "auditor" and task.module == "capabilities/greeting" and not audits:
            audits.append(task)
            report = good(task)
            if problem == "missing scenarios":
                report["requirements"] = []
            else:
                reason_key = "possible_impact" if problem == "wrong field" else "reason"
                report["recheck"] = [
                    {"requirement": "Existing requirement", "location": "test_greeting.py:1", reason_key: "Verify it"}
                ]
            return report
        return good(task)

    implement, runner = implementation(about_project, handler, max_attempts=1, out=progress.append)
    assert implement.run("add-about")["archived"]
    greeting = [task for task in runner.tasks if task.module == "capabilities/greeting"]
    assert [task.role for task in greeting] == ["coder", "auditor", "auditor"]
    initial_checks, retry_checks = [
        [line for line in task.prompt.splitlines() if line.endswith(": passed")] for task in greeting[-2:]
    ]
    assert initial_checks
    assert retry_checks == initial_checks
    assert "Previously accepted requirement names: (none)" in greeting[-1].prompt
    assert f"Invalid audit report. {expected_error}" in greeting[-1].prompt
    assert '"verdict": "accepted"' in greeting[-1].prompt
    assert '"reason" (the possible impact)' in greeting[1].prompt
    events = [json.loads(line) for line in event_path(Project(about_project), "add-about").read_text().splitlines()]
    audits = [
        event
        for event in events
        if event["event"] == "task_finished"
        and event["module"] == "capabilities/greeting"
        and event["role"] == "auditor"
    ]
    assert [(event["attempt"], event["status"]) for event in audits] == [(1, "failed"), (2, "accepted")]
    assert audits[0]["detail"].startswith(f"Invalid audit report. {expected_error}")
    assert any("auditor (attempt 1): failed (Invalid audit report." in line for line in progress)
    assert "  capabilities/greeting / auditor (attempt 2): accepted (ok)" in progress


@pytest.mark.parametrize("kind", ["needs_design", "out_of_scope"])
def test_audit_routes_non_regression_blockers_without_rewriting_module(about_project, kind):
    approve(about_project)

    def handler(task):
        if task.role != "auditor":
            return good(task)
        return {
            "verdict": "rejected",
            "requirements": [],
            "findings": [
                {"id": "F1", "kind": kind, "location": "tests/conftest.py:1", "message": "requires a decision"},
            ],
        }

    implement, runner = implementation(about_project, handler)
    with pytest.raises(ImplementationError) as caught:
        implement.run("add-about")
    assert caught.value.needs_design == (kind == "needs_design")
    assert "tests/conftest.py:1: requires a decision" in caught.value.details[0]
    assert [role for _, role in roles(runner)] == ["coder", "auditor"]


def test_needs_design_stops_and_blocks_dependents(about_project):
    approve(about_project)

    def handler(task):
        if task.role == "coder":
            return {"status": "needs_design", "reason": "greeting needs a locale"}
        return good(task)

    implement, runner = implementation(about_project, handler)

    with pytest.raises(ImplementationError) as caught:
        implement.run("add-about")
    assert caught.value.needs_design
    assert caught.value.details == ["capabilities/greeting: needs_design: greeting needs a locale"]
    assert {module for module, _ in roles(runner)} == {"capabilities/greeting"}


def test_a_rerun_resumes_without_redoing_verified_modules(about_project):
    approve(about_project)

    def failing(task):
        if task.role == "coder" and task.module == "features/about":
            return {"status": "failed", "reason": "crashed"}
        return good(task)

    first, _ = implementation(about_project, failing, max_attempts=1)
    with pytest.raises(ImplementationError, match="rerun `bare-web-py implement add-about` to resume"):
        first.run("add-about")
    assert not (about_project / "app" / "capabilities" / "greeting" / "__init__.py").exists()
    accepted = about_project / ".bare/runs/add-about/modules/capabilities-greeting"
    assert (accepted / "app" / "capabilities" / "greeting" / "__init__.py").is_file()
    path = event_path(Project(about_project), "add-about")
    previous = snapshot(path, "add-about")
    assert previous["status"] == "failed"
    assert previous["modules"]["features/about"]["tasks"]["coder"]["detail"] == "crashed"

    second, runner = implementation(about_project, good)
    second.run("add-about")

    assert {module for module, _ in roles(runner)} == {"features/about"}
    assert all("crashed" in task.prompt for task in runner.tasks if task.role == "coder")
    assert not (about_project / "openspec" / "changes" / "add-about").exists()
    resumed = snapshot(path, "add-about")
    assert resumed["run"] != previous["run"]
    assert resumed["status"] == "done"
    assert resumed["modules"]["capabilities/greeting"] == {"status": "done", "tasks": {}}



@pytest.mark.parametrize(
    ("edit", "reuse_greeting", "keep_feedback"),
    [
        ("feature spec", True, False),
        ("design rationale", True, True),
        ("capability spec", False, False),
        ("dependency graph", False, False),
        ("shared fixtures", False, False),
        ("saved output", False, False),
    ],
)
def test_reapproval_reuses_only_compatible_modules(about_project, edit, reuse_greeting, keep_feedback):
    approve(about_project)

    def failing(task):
        if task.module == "features/about" and task.role == "auditor":
            return {
                "verdict": "rejected",
                "requirements": audit_results(task, {("About page", "Greeting"): "no_evidence"}),
                "findings": [
                    {
                        "id": "F1",
                        "kind": "test_defect",
                        "requirement": "About page",
                        "scenario": "Greeting",
                        "location": "tests/features/about/test_about.py:5",
                        "message": "assert the entire greeting",
                        "expected": "an exact greeting assertion",
                        "observed": "a partial greeting assertion",
                    }
                ],
            }
        return good(task)

    first, _ = implementation(about_project, failing, max_attempts=1)
    with pytest.raises(ImplementationError):
        first.run("add-about")

    project = Project(about_project)
    change = project.change_dir("add-about")
    rationale = change / "design.md"
    rationale.write_text(rationale.read_text() + "\nClarify the design rationale.\n")
    if edit.endswith(" spec"):
        module = "features/about" if edit == "feature spec" else "capabilities/greeting"
        spec = change / "specs" / module / "spec.md"
        spec.write_text(spec.read_text().replace("SHALL", "MUST"))
    elif edit == "dependency graph":
        draft = project.draft_graph_path
        graph = json.loads(draft.read_text())
        greeting = next(capability for capability in graph["capabilities"] if capability["name"] == "greeting")
        greeting["dependencies"] = ["ui"]
        draft.write_text(json.dumps(graph))
    elif edit == "shared fixtures":
        conftest = about_project / "tests/conftest.py"
        conftest.write_text(conftest.read_text() + "\n# Shared test fixture change.\n")
    elif edit == "saved output":
        accepted = about_project / ".bare/runs/add-about/modules/capabilities-greeting"
        code = accepted / "app/capabilities/greeting/__init__.py"
        code.write_text(code.read_text() + "\n# Unexpected edit to the accepted output.\n")

    progress = []

    def check_reused_module_before_feature(task):
        if task.module == "features/about" and task.role == "coder":
            assert "  capabilities/greeting / level-check: passed" in progress
            assert ("assert the entire greeting" in task.prompt) == keep_feedback
        return good(task)

    second, runner = implementation(about_project, check_reused_module_before_feature, out=progress.append)
    approvals = []
    assert second.approvals.status("add-about")["approved"] is False

    def request_approval(design, reason):
        approvals.append(design.change_id)
        approve(about_project)

    second.request_approval = request_approval
    assert second.run("add-about")["archived"]
    assert approvals == ["add-about"]
    expected = [("features/about", "coder"), ("features/about", "auditor")]
    if not reuse_greeting:
        expected[:0] = [("capabilities/greeting", "coder"), ("capabilities/greeting", "auditor")]
    assert roles(runner) == expected


def test_failed_level_check_invalidates_reused_dependents(about_project):
    class FailingCheck(Commands):
        def __init__(self, database_suffix):
            super().__init__()
            self.database_suffix = database_suffix

        def __call__(self, command, cwd, env):
            status = super().__call__(command, cwd, env)
            if command[2:3] == ["ruff"] and env["TEST_DATABASE_URL"].endswith(self.database_suffix):
                return 1
            return status

    approve(about_project)
    first, _ = implementation(about_project, good, commands=FailingCheck("_finalize_check"))
    with pytest.raises(ImplementationError, match="whole-project check failed"):
        first.run("add-about")

    design = Project(about_project).change_dir("add-about") / "design.md"
    design.write_text(design.read_text() + "\nClarify the design rationale.\n")
    approve(about_project)

    second, runner = implementation(about_project, good, commands=FailingCheck("_greeting_level_check"))
    with pytest.raises(ImplementationError, match="greeting: checks failed after merging"):
        second.run("add-about")
    assert runner.tasks == []

    third, runner = implementation(about_project, good)
    assert third.run("add-about")["archived"]
    assert [task.module for task in runner.tasks if task.role == "coder"] == list(MODULES)


def test_material_changes_during_implementation_stop_it(about_project):
    approve(about_project)

    def handler(task):
        if task.module == "capabilities/greeting" and task.role == "auditor":
            design = about_project / "openspec" / "changes" / "add-about" / "design.md"
            design.write_text("changed behind the approval\n")
        return good(task)

    implement, _ = implementation(about_project, handler)

    with pytest.raises(ApprovalError, match="changed since approval"):
        implement.run("add-about")


def test_archive_failure_keeps_current_graph_and_draft_for_retry(about_project, monkeypatch):
    approve(about_project)
    project = Project(about_project)
    current = project.graph_path.read_bytes()
    draft = project.draft_graph_path.read_bytes()

    def fail_archive(self, change_id):
        assert self.root != about_project
        assert (self.root / "app/dependencies.json").read_bytes() == current
        raise ToolError(f"could not archive {change_id}")

    with monkeypatch.context() as patch:
        patch.setattr(FakeOpenSpec, "archive", fail_archive)
        first, _ = implementation(about_project, good)
        with pytest.raises(ToolError, match="could not archive add-about"):
            first.run("add-about")

    assert project.graph_path.read_bytes() == current
    assert project.draft_graph_path.read_bytes() == draft
    assert project.change_dir("add-about").is_dir()
    second, runner = implementation(about_project, good)
    assert second.run("add-about")["archived"]
    assert runner.tasks == []
    assert project.graph_path.read_bytes() == draft
    assert not project.draft_graph_path.exists()


def test_publishes_uncommitted_design_without_overwriting_unrelated_edits(about_project):
    git = Git(about_project)
    before = git.head()
    note = about_project / "notes.txt"
    note.write_text("start")
    approve(about_project)

    def edit_while_running(task):
        note.write_text("user edit")
        return good(task)

    implement, _ = implementation(about_project, edit_while_running)

    assert implement.run("add-about")["archived"]
    assert note.read_text() == "user edit"
    assert git.head() == before


def test_preserves_verified_output_when_publication_conflicts(about_project):
    approve(about_project)
    code = about_project / "app" / "features" / "about" / "__init__.py"

    def edit_while_running(task):
        code.parent.mkdir(parents=True, exist_ok=True)
        code.write_text("# Work from the user")
        return good(task)

    implement, _ = implementation(about_project, edit_while_running)
    with pytest.raises(ToolError, match="working files changed since the snapshot"):
        implement.run("add-about")

    assert code.read_text() == "# Work from the user"
    assert (about_project / "app/dependencies.draft.json").is_file()
    output = about_project / ".bare/runs/add-about/final"
    assert (output / "app/features/about/__init__.py").is_file()
    assert not (output / "app/dependencies.draft.json").exists()
