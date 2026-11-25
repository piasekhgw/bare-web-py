import json

import pytest
from conftest import approve

from bare.approval import Approvals, approved_inputs, is_approved_input
from bare.errors import ApprovalError, UsageError
from bare.git import Git
from bare.project import Project


@pytest.fixture
def approvals(about_project):
    return Approvals(Project(about_project))


def test_requires_an_interactive_terminal(approvals):
    with pytest.raises(ApprovalError, match="interactive terminal"):
        approvals.approve("add-about", is_interactive=lambda: False, prompt=lambda _: "add-about")


def test_requires_the_typed_change_id(approvals):
    with pytest.raises(ApprovalError, match="did not match"):
        approvals.approve("add-about", is_interactive=lambda: True, prompt=lambda _: "yes", out=lambda _: None)
    assert not approvals.record_path("add-about").exists()


def test_requires_a_committed_design(about_project, approvals):
    (about_project / "openspec" / "changes" / "add-about" / "design.md").write_text("changed\n")

    with pytest.raises(UsageError, match="commit the design first"):
        approvals.approve("add-about", is_interactive=lambda: True, prompt=lambda _: "add-about")


def test_records_a_signed_approval_outside_the_repository(about_project, approvals, tmp_path):
    approve(about_project)

    status = approvals.status("add-about")
    assert status["approved"] is True
    assert status["baseline"] == Git(about_project).head()
    path = approvals.record_path("add-about")
    assert path.is_relative_to(tmp_path / "bare-config")
    assert (tmp_path / "bare-config" / "key").stat().st_mode & 0o777 == 0o600
    record = json.loads(path.read_text())
    assert "openspec/changes/add-about/specs/features/about/spec.md" in record["files"]
    assert "openspec/changes/add-about/tasks.md" not in record["files"]


def test_material_changes_invalidate_the_approval(about_project, approvals):
    approve(about_project)
    spec = about_project / "openspec" / "changes" / "add-about" / "specs" / "features" / "about" / "spec.md"
    spec.write_text(spec.read_text() + "\n")

    with pytest.raises(ApprovalError, match="changed since approval") as caught:
        approvals.verify("add-about")
    assert caught.value.details == ["openspec/changes/add-about/specs/features/about/spec.md"]


@pytest.mark.parametrize("relative", ["dependencies.json", "dependencies.draft.json"])
def test_dependency_graphs_are_approved_inputs(about_project, approvals, relative):
    approve(about_project)
    path = about_project / relative
    path.write_text(path.read_text() + "\n")

    with pytest.raises(ApprovalError, match="changed since approval") as caught:
        approvals.verify("add-about")
    assert caught.value.details == [relative]


def test_task_progress_does_not_invalidate_the_approval(about_project, approvals):
    approve(about_project)
    (about_project / "openspec" / "changes" / "add-about" / "tasks.md").write_text("- [x] 1.1 done\n")

    assert approvals.verify("add-about").change == "add-about"


def test_forged_records_are_rejected(about_project, approvals):
    approve(about_project)
    path = approvals.record_path("add-about")
    record = json.loads(path.read_text())
    record["baseline"] = "0" * 40
    path.write_text(json.dumps(record))

    with pytest.raises(ApprovalError, match="invalid signature"):
        approvals.verify("add-about")


def test_missing_approval(approvals):
    with pytest.raises(ApprovalError, match="a human runs `bare approve add-about`"):
        approvals.verify("add-about")


def test_approved_inputs(about_project):
    inputs = approved_inputs(Project(about_project), "add-about")

    assert "dependencies.json" in inputs
    assert "dependencies.draft.json" in inputs
    assert is_approved_input("dependencies.draft.json", "add-about")
    assert "openspec/specs/features/home/spec.md" in inputs
    assert is_approved_input("openspec/specs/x/spec.md", "add-about")
    assert not is_approved_input("openspec/changes/add-about/tasks.md", "add-about")
    assert not is_approved_input("app/main.py", "add-about")
