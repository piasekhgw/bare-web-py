import json
import subprocess

import pytest

from bare_web_py.errors import ToolError, ValidationError
from bare_web_py.openspec import OpenSpec
from bare_web_py.specs import Delta, Requirement, Scenario, Spec, apply, effective


def requirement(name, *scenarios):
    return Requirement(name, f"{name} SHALL work.", tuple(Scenario(s, "- **WHEN** x") for s in scenarios))


MAIN = Spec("capabilities/a", "Purpose.", (requirement("One", "s1"), requirement("Two", "s2")))


def test_applies_deltas_in_openspec_order():
    deltas = [
        Delta("capabilities/a", "ADDED", requirement("Three", "s3")),
        Delta("capabilities/a", "MODIFIED", requirement("Uno", "s1b")),
        Delta("capabilities/a", "REMOVED", requirement("Two")),
        Delta("capabilities/a", "RENAMED", rename=("One", "Uno")),
    ]

    spec = apply(MAIN, "capabilities/a", deltas)

    assert [r.name for r in spec.requirements] == ["Uno", "Three"]
    assert spec.scenarios() == {("Uno", "s1b"), ("Three", "s3")}
    assert spec.purpose == "Purpose."


@pytest.mark.parametrize(
    ("delta", "message"),
    [
        (Delta("capabilities/a", "ADDED", requirement("One")), "cannot add existing requirement 'One'"),
        (Delta("capabilities/a", "MODIFIED", requirement("Nope")), "cannot modify missing requirement 'Nope'"),
        (Delta("capabilities/a", "REMOVED", requirement("Nope")), "cannot remove missing requirement 'Nope'"),
        (Delta("capabilities/a", "RENAMED", rename=("Nope", "X")), "cannot rename missing requirement 'Nope'"),
        (
            Delta("capabilities/a", "RENAMED", rename=("One", "Two")),
            "cannot rename 'One' to existing requirement 'Two'",
        ),
    ],
)
def test_rejects_deltas_that_do_not_apply(delta, message):
    with pytest.raises(ValidationError) as caught:
        apply(MAIN, "capabilities/a", [delta])
    assert caught.value.details == [f"capabilities/a: {message}"]


def test_effective_specs_add_new_specs():
    specs = effective({"capabilities/a": MAIN}, [Delta("features/b", "ADDED", requirement("Page", "Shows"))])

    assert specs["capabilities/a"] is MAIN
    assert specs["features/b"].scenarios() == {("Page", "Shows")}


def fake_cli(responses):
    calls = []

    def run(command, cwd):
        calls.append(command[1:])
        key = " ".join(command[1:3])
        code, stdout = responses[key]
        return subprocess.CompletedProcess(command, code, stdout=stdout, stderr="")

    return run, calls


def test_reads_the_openspec_json(tmp_path):
    change = {
        "deltas": [
            {
                "spec": "features/b",
                "operation": "ADDED",
                "requirement": {"name": "Page", "text": "SHALL", "scenarios": [{"name": "Shows", "rawText": "- x"}]},
            },
            {"spec": "features/b", "operation": "RENAMED", "rename": {"from": "Old", "to": "New"}},
        ]
    }
    validation = {
        "items": [
            {"id": "c", "type": "change", "valid": False, "issues": [{"level": "ERROR", "path": "x", "message": "bad"}]}
        ]
    }
    spec = {"id": "features/b", "title": "b", "overview": "Purpose.", "requirements": []}
    run, calls = fake_cli(
        {
            "--version": (0, "2.1.1\n"),
            "show c": (0, json.dumps(change)),
            "validate c": (1, json.dumps(validation)),
            "list --specs": (0, json.dumps({"specs": [{"id": "features/b", "requirementCount": 0}]})),
            "show features/b": (0, json.dumps(spec)),
        }
    )
    openspec = OpenSpec(tmp_path, run=run)

    assert openspec.change_deltas("c") == [
        Delta("features/b", "ADDED", Requirement("Page", "SHALL", (Scenario("Shows", "- x"),))),
        Delta("features/b", "RENAMED", rename=("Old", "New")),
    ]
    assert openspec.validate_change("c") == ["c: ERROR x: bad"]
    assert openspec.specs() == {"features/b": Spec("features/b", "Purpose.")}
    assert calls[0] == ["--version"]


def test_openspec_accepts_an_informational_note_for_a_graph_only_change(tmp_path):
    validation = {
        "items": [
            {
                "id": "rewire",
                "valid": True,
                "issues": [{"level": "INFO", "path": "file", "message": "skip_specs is set"}],
            }
        ]
    }
    run, _ = fake_cli({"--version": (0, "2.1.1"), "validate rewire": (0, json.dumps(validation))})

    assert OpenSpec(tmp_path, run=run).validate_change("rewire") == []


def test_requires_the_pinned_version(tmp_path):
    run, _ = fake_cli({"--version": (0, "1.0.0\n")})

    with pytest.raises(ToolError, match="openspec 2.1.1 is required, found 1.0.0"):
        OpenSpec(tmp_path, run=run).check_version()


def test_reports_a_missing_openspec(tmp_path):
    def run(command, cwd):
        raise FileNotFoundError(command[0])

    with pytest.raises(ToolError, match="openspec is not installed: npm install -g @fission-ai/openspec@2.1.1"):
        OpenSpec(tmp_path, run=run).check_version()


def test_reports_openspec_errors(tmp_path):
    error = {"status": [{"severity": "error", "code": "show_error", "message": "Unknown change 'zz'"}]}
    run, _ = fake_cli({"--version": (0, "2.1.1"), "show zz": (1, json.dumps(error))})

    with pytest.raises(ValidationError) as caught:
        OpenSpec(tmp_path, run=run).change_deltas("zz")
    assert caught.value.details == ["Unknown change 'zz'"]
