import json
import shutil

import pytest
from conftest import ABOUT, FakeOpenSpec, approve

from bare.approval import Approvals
from bare.errors import ApprovalError, ImplementationError, ToolError
from bare.git import Git
from bare.graph import load
from bare.project import Project
from bare.runner import FakeRunner, Runners
from bare.scheduler import Implementation
from bare.status import event_path, snapshot

MODULES = ("capabilities/greeting", "features/about")


def copy_fixture(role, task):
    kind = "tests" if role == "tester" else "app"
    source = ABOUT / role / kind / task.module
    shutil.copytree(source, task.workdir / kind / task.module, dirs_exist_ok=True)


def good(task):
    if task.role == "auditor":
        return {"verdict": "accepted", "requirements": [], "findings": [], "summary": "ok"}
    copy_fixture(task.role, task)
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
    approve(about_project)
    draft = (about_project / "app/dependencies.draft.json").read_bytes()
    openspec = FakeOpenSpec(about_project)
    commands = Commands()
    progress = []
    registrations = {}

    def handle(task):
        registrations.setdefault(task.module, (task.workdir / "app" / "entrypoints.py").read_text())
        assert not (task.workdir / "app" / "features" / "home").exists()
        assert not (task.workdir / "tests" / "features" / "home").exists()
        assert progress[-1] == f"  {task.module} / {task.role} (attempt 1): running"
        return good(task)

    implement, runner = implementation(about_project, handle, commands=commands, openspec=openspec, out=progress.append)

    result = implement.run("add-about")

    assert roles(runner) == [
        ("capabilities/greeting", "tester"),
        ("capabilities/greeting", "coder"),
        ("capabilities/greeting", "auditor"),
        ("features/about", "tester"),
        ("features/about", "coder"),
        ("features/about", "auditor"),
    ]
    assert result["archived"] is True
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
    for task in runner.tasks[-3:]:
        assert "About page" in task.prompt
        assert "Greeting text" in task.prompt
        assert "Subresource Integrity" in task.prompt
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
    assert "postgresql+psycopg://localhost/acme_test_capabilities_greeting" in databases
    assert "postgresql+psycopg://localhost/acme_test_features_about" in databases


def test_promotes_a_legacy_graph_into_app(about_project):
    project = Project(about_project)
    for path in (project.graph_path, project.draft_graph_path):
        path.rename(about_project / path.name)
    expected = project.draft_graph_path.read_bytes()
    approve(about_project)
    implement, _ = implementation(about_project, good)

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
        if task.role == "tester" and task.module == "capabilities/greeting" and not attempts:
            attempts.append(task)
            (task.workdir / "app" / "main.py").write_text("hacked\n")
        return good(task)

    implement, runner = implementation(about_project, handler)
    implement.run("add-about")

    assert "hacked" not in (about_project / "app" / "main.py").read_text()
    retry = [task for task in runner.tasks if task.module == "capabilities/greeting" and task.role == "tester"][1]
    assert "outside its write scope (discarded): app/main.py" in retry.prompt


def test_defective_tests_go_back_to_the_tester(about_project):
    approve(about_project)
    reported = []

    def handler(task):
        if task.role == "coder" and task.module == "features/about" and not reported:
            reported.append(task)
            return {"status": "test_defect", "reason": "test_about expects the wrong text"}
        return good(task)

    implement, runner = implementation(about_project, handler)
    implement.run("add-about")

    about = [role for module, role in roles(runner) if module == "features/about"]
    assert about == ["tester", "coder", "tester", "coder", "auditor"]
    assert "test_about expects the wrong text" in runner.tasks[-3].prompt


def test_audit_rejection_returns_to_the_coder(about_project):
    approve(about_project)
    verdicts = []

    def handler(task):
        if task.role == "auditor" and task.module == "capabilities/greeting" and not verdicts:
            verdicts.append(task)
            return {"verdict": "rejected", "findings": [{"severity": "high", "message": "trims too much"}]}
        return good(task)

    implement, runner = implementation(about_project, handler)
    implement.run("add-about")

    greeting = [task for task in runner.tasks if task.module == "capabilities/greeting"]
    assert [task.role for task in greeting] == ["tester", "coder", "auditor", "coder", "auditor"]
    assert "trims too much" in greeting[3].prompt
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
    with pytest.raises(ImplementationError, match="rerun `bare implement add-about` to resume"):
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
    assert not (about_project / "openspec" / "changes" / "add-about").exists()
    resumed = snapshot(path, "add-about")
    assert resumed["run"] != previous["run"]
    assert resumed["status"] == "done"
    assert resumed["modules"]["capabilities/greeting"] == {"status": "done", "tasks": {}}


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
