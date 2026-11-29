import json

import pytest
from conftest import approve

from bare_web_py.approval import Approvals, approved_inputs, is_approved_input
from bare_web_py.errors import ApprovalError
from bare_web_py.git import Git
from bare_web_py.project import Project
from bare_web_py.snapshot import fingerprint, manifest


@pytest.fixture
def approvals(about_project):
    return Approvals(Project(about_project))


def test_approves_an_uncommitted_design(about_project, approvals):
    change = about_project / "openspec" / "changes" / "add-about" / "design.md"
    change.write_text(change.read_text() + "\nNew detail.\n")

    approval = approvals.approve("add-about")
    assert approval.baseline == fingerprint(manifest(about_project))
    assert not Git(about_project).is_clean()


def test_rejects_changes_made_while_recording_approval(about_project, approvals):
    def mutate(_):
        (about_project / "notes.txt").write_text("changed while waiting")

    with pytest.raises(ApprovalError, match="changed while recording approval"):
        approvals.approve("add-about", out=mutate)
    assert not approvals.record_path("add-about").exists()


def test_records_a_signed_approval_outside_the_repository(about_project, approvals, tmp_path):
    approve(about_project)

    status = approvals.status("add-about")
    assert status["approved"] is True
    assert status["baseline"] == fingerprint(manifest(about_project))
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


@pytest.mark.parametrize("relative", ["app/dependencies.json", "app/dependencies.draft.json"])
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
    with pytest.raises(ApprovalError, match="a developer must invoke `bare-web-py implement add-about`"):
        approvals.verify("add-about")


def test_approved_inputs(about_project):
    inputs = approved_inputs(Project(about_project), "add-about")

    assert "app/dependencies.json" in inputs
    assert "app/dependencies.draft.json" in inputs
    assert is_approved_input("app/dependencies.draft.json", "add-about")
    assert "openspec/specs/features/home/spec.md" in inputs
    assert is_approved_input("openspec/specs/x/spec.md", "add-about")
    assert not is_approved_input("openspec/changes/add-about/tasks.md", "add-about")
    assert not is_approved_input("app/main.py", "add-about")
