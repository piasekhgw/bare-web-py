import json

import pytest
from conftest import FakeOpenSpec, add_change

from bare import design
from bare.errors import UsageError, ValidationError
from bare.project import Project


def validate(root, change="add-about", issues=None):
    return design.validate(Project(root), FakeOpenSpec(root, issues), change)


def errors(root, **kwargs):
    with pytest.raises(ValidationError) as caught:
        validate(root, **kwargs)
    return caught.value.details


def test_valid_change_and_its_plan(about_project):
    result = validate(about_project)

    assert result.plan.added == ["capabilities/greeting", "features/about"]
    assert result.plan.levels == [["capabilities/greeting"]]
    assert result.plan.features == ["features/about"]
    assert result.plan.recheck == []
    assert result.specs["features/about"].scenarios() == {("About page", "Greeting")}
    assert result.specs["features/home"].scenarios() == {("Home page", "Showcase")}


def test_context_lists_the_modules(about_project):
    context = design.context(Project(about_project))

    assert context["changes"] == ["add-about"]
    (home,) = context["architecture"]["features"]
    assert home["name"] == "home"
    assert home["dependencies"] == [
        {"capability": "ui", "imports": ["APP_NAME", "badge", "button", "card", "input_field", "layout", "modal"]}
    ]


def test_unknown_change(project):
    with pytest.raises(UsageError, match="no change 'nope'"):
        validate(project, change="nope")
    with pytest.raises(UsageError, match="invalid change id"):
        validate(project, change="Bad_Id")


def test_reports_openspec_issues(about_project):
    assert errors(about_project, issues=["add-about: ERROR proposal.md: missing Why"]) == [
        "openspec: add-about: ERROR proposal.md: missing Why"
    ]


def test_every_module_needs_a_spec(project):
    change = add_change(project, commit=False)
    (change / "specs" / "capabilities" / "greeting" / "spec.md").unlink()

    assert errors(project) == [
        "capabilities/greeting: an added module needs delta specs (specs/capabilities/greeting/spec.md)",
        "capabilities/greeting: the module has no requirements in its effective spec",
    ]


def test_delta_specs_must_name_modules(project):
    change = add_change(project, commit=False)
    stray = change / "specs" / "features" / "stray" / "spec.md"
    stray.parent.mkdir(parents=True)
    stray.write_text("## ADDED Requirements\n\n### Requirement: X\nX SHALL.\n\n#### Scenario: Y\n- y\n")

    assert errors(project) == ["delta spec specs/features/stray/ is not the ID of a module of the target graph"]


def test_removed_modules_must_remove_their_requirements(project):
    change = add_change(project, commit=False)
    graph = json.loads((change / "architecture.json").read_text())
    graph["features"] = [feature for feature in graph["features"] if feature["name"] != "home"]
    (change / "architecture.json").write_text(json.dumps(graph))

    assert errors(project) == ["features/home: a removed module's delta specs must remove all its requirements"]

    home = change / "specs" / "features" / "home" / "spec.md"
    home.parent.mkdir(parents=True)
    home.write_text("## REMOVED Requirements\n\n### Requirement: Home page\n**Reason**: gone\n")
    assert validate(project).plan.removed == ["features/home"]


def test_invalid_target_graph(project):
    change = add_change(project, commit=False)
    (change / "architecture.json").write_text('{"capabilities": [], "features": [{"name": "x"}]}')

    assert any("features.0.entrypoints: Field required" in error for error in errors(project))
