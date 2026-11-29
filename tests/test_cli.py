import io
import json
from importlib.metadata import version

import pytest
from conftest import ABOUT, FakeOpenSpec, approve
from test_scheduler import Commands, good

from bare_web_py import errors, runner
from bare_web_py import status as implementation_status
from bare_web_py.cli import CLI
from bare_web_py.graph import DependencyGraph
from bare_web_py.initializer import parse_tools
from bare_web_py.runner import FakeRunner, Runners


def run_cli(*argv, cwd, interactive=False, answer="", runner=None):
    out, err = io.StringIO(), io.StringIO()
    fake = FakeRunner(runner or good)
    cli = CLI(
        out=out,
        err=err,
        cwd=cwd,
        openspec_factory=FakeOpenSpec,
        runners_factory=lambda root, model, selected, roles: Runners(fake, fake),
        command_runner=Commands(),
        is_interactive=lambda: interactive,
        prompt=lambda _: answer if interactive else pytest.fail("unexpected interactive prompt"),
    )
    return cli.run(list(argv)), out.getvalue(), err.getvalue()


def test_design_model_requires_generation(tmp_path):
    status, out, _ = run_cli("design", "--model", "test-model", "--json", cwd=tmp_path)

    assert status == errors.USAGE
    assert json.loads(out)["errors"] == ["--model requires --generate or --draft"]


def test_implement_passes_model_to_runner_configuration(about_project):
    calls = []

    def configure(root, model, selected, roles):
        calls.append((root, model, selected, roles))
        fake = FakeRunner(good)
        return Runners(fake, fake)

    cli = CLI(
        cwd=about_project,
        out=io.StringIO(),
        err=io.StringIO(),
        openspec_factory=FakeOpenSpec,
        runners_factory=configure,
        command_runner=Commands(),
    )
    status = cli.run(
        ["implement", "add-about", "--runner", "copilot", "--model", "test-model", "--coder-model", "coding"]
    )
    assert status == errors.OK
    assert calls == [(about_project, "test-model", "copilot", {"coder": "coding"})]


def test_version_and_help(tmp_path):
    assert run_cli("version", cwd=tmp_path)[:2] == (0, version("bare-web-py") + "\n")
    status, out, _ = run_cli(cwd=tmp_path)
    assert status == 0
    assert "bare-web-py implement <change-id>" in out


def test_unknown_command_is_a_usage_error(tmp_path):
    assert run_cli("frobnicate", cwd=tmp_path)[0] == errors.USAGE


def test_parse_tools():
    assert parse_tools("github-copilot, claude,claude") == ["claude", "copilot"]
    for value in ("", "cursor"):
        with pytest.raises(errors.UsageError):
            parse_tools(value)


def test_init_creates_the_application_with_skills(tmp_path):
    status, out, _ = run_cli("init", "shop", "--tools", "claude,codex", cwd=tmp_path)

    root = tmp_path / "shop"
    assert status == 0
    assert "uv sync" in out
    assert (root / "app" / "main.py").is_file()
    assert (root / ".git").is_dir()
    config = (root / "pyproject.toml").read_text()
    assert 'tools = ["claude", "codex"]' in config
    assert 'runner = "claude"\nauditor = "codex"\n' in config
    assert (root / ".agents" / "skills" / "bare-web-py-design" / "SKILL.md").is_file()
    assert (root / ".claude" / "skills" / "bare-web-py-implement" / "SKILL.md").is_file()
    assert (root / "CLAUDE.md").read_text() == "@AGENTS.md\n"
    assert (root / ".agents" / "skills" / "openspec-propose").is_dir()
    for skill in ("openspec-apply-change", "openspec-archive-change", "openspec-sync-specs"):
        assert not (root / ".agents" / "skills" / skill).exists()
        assert not (root / ".claude" / "skills" / skill).is_symlink()


def test_tools_add_preserves_project_configuration_and_is_idempotent(tmp_path):
    assert run_cli("init", "shop", "--tools", "codex", cwd=tmp_path)[0] == errors.OK
    root = tmp_path / "shop"
    config = root / "pyproject.toml"
    original = config.read_text().replace('tools = ["codex"]', 'tools = [ # enabled tools\n    "codex",\n]')
    config.write_text(original)
    skills = root / ".agents" / "skills"
    shared_skill = skills / "bare-web-py-design" / "SKILL.md"
    shared_skill.write_text("Custom design skill")
    claude_instructions = root / "CLAUDE.md"
    claude_instructions.write_text("Custom Claude instructions")

    status, out, _ = run_cli("tools", "add", "claude", "--json", cwd=root / "app")

    assert status == errors.OK
    assert json.loads(out)["tools"] == ["claude", "codex"]
    assert config.read_text() == original.replace("tools = [", 'tools = ["claude", ')
    assert (root / ".claude" / "skills" / "bare-web-py-design" / "SKILL.md").read_text() == "Custom design skill"
    assert claude_instructions.read_text() == "Custom Claude instructions"
    assert (skills / "openspec-propose" / "SKILL.md").is_file()
    for skill in ("openspec-apply-change", "openspec-archive-change", "openspec-sync-specs"):
        assert not (skills / skill).exists()
        assert not (root / ".claude" / "skills" / skill).is_symlink()
    assert runner.configured(root, selected_runner="claude").implementer.command[0] == "claude"

    updated = config.read_bytes()
    status, out, _ = run_cli("tools", "add", "claude", "--json", cwd=root)
    assert status == errors.OK
    assert json.loads(out)["added"] is False
    assert config.read_bytes() == updated


def test_tools_add_migrates_legacy_selection(tmp_path):
    assert run_cli("init", "shop", "--tools", "codex", cwd=tmp_path)[0] == errors.OK
    root = tmp_path / "shop"
    config = root / "pyproject.toml"
    config.write_text(config.read_text().replace('tools = ["codex"]\n', ""))
    (root / ".agents" / "skills" / ".openspec-target").write_text("codex\n")

    status, out, _ = run_cli("tools", "add", "copilot", "--json", cwd=root)

    assert status == errors.OK
    assert json.loads(out)["tools"] == ["codex", "copilot"]
    assert runner.configured(root).implementer.command[0] == "codex"
    assert runner.configured(root, selected_runner="copilot").implementer.command[0] == "copilot"


def test_init_records_model_defaults(tmp_path):
    status, _, _ = run_cli(
        "init",
        "shop",
        "--tools",
        "claude",
        "--model",
        "sonnet",
        "--designer-model",
        "opus",
        "--auditor-model",
        "haiku",
        cwd=tmp_path,
    )

    root = tmp_path / "shop"
    assert status == errors.OK
    assert runner.designer_model(root) == "opus"
    assert runner.configured(root).for_role("auditor").command[:3] == ["claude", "--model", "haiku"]
    assert runner.configured(root).for_role("coder").command[:3] == ["claude", "--model", "sonnet"]
    status, out, _ = run_cli("design", "--json", cwd=root)
    assert status == errors.OK
    assert json.loads(out)["context"]["designer_model"] == "opus"


def test_init_without_claude_writes_no_claude_files(tmp_path):
    status, _, _ = run_cli("init", "shop", "--tools", "codex", "--json", cwd=tmp_path)

    assert status == 0
    assert not (tmp_path / "shop" / "CLAUDE.md").exists()
    assert not (tmp_path / "shop" / ".claude").exists()
    assert 'runner = "codex"\nauditor = "codex"\n' in (tmp_path / "shop" / "pyproject.toml").read_text()


def test_init_asks_for_tools_when_interactive(tmp_path):
    status, _, _ = run_cli("init", "shop", cwd=tmp_path, interactive=True, answer="copilot")

    assert status == 0
    assert 'runner = "copilot"' in (tmp_path / "shop" / "pyproject.toml").read_text()


@pytest.mark.parametrize("argv", [["init", "shop"], ["init", "shop", "--tools", "cursor"]])
def test_init_usage_errors(tmp_path, argv):
    status, out, _ = run_cli(*argv, "--json", cwd=tmp_path)

    assert status == errors.USAGE
    assert json.loads(out)["ok"] is False
    assert not (tmp_path / "shop" / "app").exists()


def test_init_refuses_a_non_empty_directory(tmp_path):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "notes.txt").write_text("mine")

    status, _, err = run_cli("init", "shop", "--tools", "claude", cwd=tmp_path)

    assert status == errors.USAGE
    assert "not empty" in err


def test_design_validates_and_reports_the_plan(about_project):
    status, out, _ = run_cli("design", "add-about", "--json", cwd=about_project / "app")

    result = json.loads(out)
    assert status == 0
    assert result["ok"] is True
    assert result["plan"]["levels"] == [{"level": 0, "modules": ["capabilities/greeting"]}]
    assert result["approval"]["approved"] is False
    assert result["next"] == "bare-web-py implement add-about"


def test_design_reads_legacy_graphs_and_saves_the_draft_under_app(about_project):
    graph = about_project / "app/dependencies.json"
    draft = about_project / "app/dependencies.draft.json"
    graph.rename(about_project / graph.name)
    legacy = draft.rename(about_project / draft.name)

    status, out, _ = run_cli("design", "add-about", "--json", cwd=about_project)
    assert status == errors.OK
    assert json.loads(out)["context"]["draft_graph"] == legacy.name

    status, out, _ = run_cli("design", "add-about", "--dependencies", legacy.name, "--json", cwd=about_project)

    assert status == errors.OK
    assert json.loads(out)["context"]["draft_graph"] == "app/dependencies.draft.json"
    assert draft.is_file()
    assert not legacy.exists()


def test_design_refuses_duplicate_graph_locations(about_project):
    draft = about_project / "app/dependencies.draft.json"
    duplicate = about_project / draft.name
    duplicate.write_bytes(draft.read_bytes())

    status, out, _ = run_cli("design", "add-about", "--json", cwd=about_project)

    assert status == errors.USAGE
    assert "both app/dependencies.draft.json and dependencies.draft.json exist" in json.loads(out)["errors"][0]
    assert duplicate.read_bytes() == draft.read_bytes()


def test_design_reports_errors(about_project):
    (about_project / "app/dependencies.draft.json").write_text("{")

    status, out, _ = run_cli("design", "add-about", "--json", cwd=about_project)

    assert status == errors.CHECK_FAILED
    assert any("app/dependencies.draft.json: invalid JSON" in error for error in json.loads(out)["errors"])


def test_design_outside_an_application(tmp_path):
    assert run_cli("design", cwd=tmp_path)[0] == errors.USAGE


def test_implement_approves_and_runs_without_terminal_input(about_project):
    status, out, err = run_cli("implement", "add-about", "--json", cwd=about_project)

    result = json.loads(out)
    assert status == 0
    assert result["archived"] is True
    assert result["modules"]["features/about"]["status"] == "done"
    assert "Approved add-about for snapshot" in err
    assert err.index("Starting implementation.") < err.index("features/about / coder (attempt 1): running")
    assert "features/about / auditor (attempt 1): accepted" in err
    assert "project / check: passed" in err


def test_implement_requests_new_approval_when_the_baseline_moves(about_project):
    approve(about_project)
    (about_project / "notes.txt").write_text("new clean baseline")

    status, out, err = run_cli("implement", "add-about", "--json", cwd=about_project)

    assert status == errors.OK
    assert json.loads(out)["archived"]
    assert "differ from the approved baseline" in err
    assert "Approved add-about for snapshot" in err


def test_status_reports_a_waiting_change(project):
    code, out, _ = run_cli("status", "add-about", "--json", cwd=project)

    assert code == errors.OK
    assert json.loads(out)["status"] == "waiting"
    assert run_cli("status", "../outside", "--json", cwd=project)[0] == errors.USAGE


def test_status_keeps_the_completed_implementation_visible(about_project):
    approve(about_project)
    assert run_cli("implement", "add-about", "--json", cwd=about_project)[0] == errors.OK
    code, out, _ = run_cli("status", "add-about", "--json", cwd=about_project)

    assert code == errors.OK
    state = json.loads(out)
    assert state["status"] == "done"
    assert state["check"] == {"stage": "check", "status": "passed"}
    assert state["modules"]["features/about"]["status"] == "done"
    assert state["modules"]["features/about"]["tasks"]["auditor"]["status"] == "accepted"
    _, out, _ = run_cli("status", "add-about", cwd=about_project)
    assert "features/about: done" in out
    assert "auditor (attempt 1): accepted" in out


def test_watch_json_stream_stops_without_an_extra_result(project, monkeypatch):
    event = {"event": "run_started", "change": "add-about", "run": "example"}

    def follow(path):
        assert path == project / ".bare/status/add-about.jsonl"
        yield event
        raise KeyboardInterrupt

    monkeypatch.setattr(implementation_status, "follow", follow)
    code, out, err = run_cli("status", "add-about", "--watch", "--json", cwd=project)

    assert code == errors.OK
    assert [json.loads(line) for line in out.splitlines()] == [event]
    assert err == ""


def test_implement_failure_exit_code(about_project):
    approve(about_project)

    def needs_design(task):
        return {"status": "needs_design", "reason": "no"} if task.role == "coder" else good(task)

    status, out, _ = run_cli(
        "implement", "add-about", "--json", "--max-attempts", "1", cwd=about_project, runner=needs_design
    )

    assert status == errors.IMPLEMENTATION
    assert json.loads(out)["errors"][1] == "capabilities/greeting: needs_design: no"


def test_check_runs_against_the_committed_graph(project):
    status, out, err = run_cli("check", "features/home", "--json", cwd=project)

    assert status == 0
    assert json.loads(out) == {
        "ok": True,
        "command": "check",
        "exit_code": 0,
        "module": "features/home",
        "passed": True,
        "failed": [],
        "problems": [],
        "errors": [],
    }
    assert "All checks passed." in err


def test_check_reports_failures(project):
    (project / "app" / "features" / "home" / "extra.py").write_text("from app.config import get_settings\n")

    status, out, _ = run_cli("check", "--json", cwd=project)

    assert status == errors.CHECK_FAILED
    assert json.loads(out)["failed"] == ["architecture and traceability"]


def test_check_unknown_module(project):
    status, _, err = run_cli("check", "features/nope", cwd=project)

    assert status == errors.USAGE
    assert "unknown module 'features/nope'" in err


def test_check_against_a_change(about_project):
    status, out, _ = run_cli("check", "capabilities/greeting", "--change", "add-about", cwd=about_project)

    assert status == errors.CHECK_FAILED
    assert "app/capabilities/greeting: missing package (__init__.py)" in out


def test_design_exposes_generated_schema_without_a_project(tmp_path):
    status, out, _ = run_cli("design", "--schema", cwd=tmp_path)
    assert status == errors.OK
    assert json.loads(out) == DependencyGraph.model_json_schema()
    assert set(json.loads(out)["$defs"]) == {"Capability", "Feature"}
    for module in json.loads(out)["$defs"].values():
        assert set(module["properties"]) == {"name", "dependencies"}
    status, out, _ = run_cli("design", "--schema", "--json", cwd=tmp_path)
    assert status == errors.OK
    assert json.loads(out)["schema"] == DependencyGraph.model_json_schema()


def test_design_submits_and_serializes_a_target(about_project):
    from bare_web_py.graph import load

    graph = about_project / "app/dependencies.draft.json"
    current = about_project / "app/dependencies.json"
    baseline = current.read_bytes()
    data = json.loads(graph.read_text())
    graph.unlink()
    candidate = about_project / "candidate.json"
    candidate.write_text(json.dumps(data))
    status, out, _ = run_cli("design", "add-about", "--dependencies", "candidate.json", "--json", cwd=about_project)

    assert status == errors.OK
    assert json.loads(out)["graph"] == data
    assert graph.read_text() == load(graph).dumps()
    assert current.read_bytes() == baseline
    assert not list((about_project / "openspec").rglob("dependencies*.json"))

    data["features"][0]["dependencies"] = ["missing"]
    candidate.write_text(json.dumps(data))
    original = graph.read_bytes()
    status, out, _ = run_cli("design", "add-about", "--dependencies", "candidate.json", "--json", cwd=about_project)

    assert status == errors.CHECK_FAILED
    assert any("unknown capability dependency capabilities/missing" in error for error in json.loads(out)["errors"])
    assert graph.read_bytes() == original

    data["features"].pop(0)
    candidate.write_text(json.dumps(data))
    status, out, _ = run_cli("design", "add-about", "--dependencies", "candidate.json", "--json", cwd=about_project)

    assert status == errors.CHECK_FAILED
    assert any("is not the ID of a module" in error for error in json.loads(out)["errors"])
    assert graph.read_bytes() == original


@pytest.mark.parametrize("valid", [True, False])
def test_design_draft_validates_both_artifacts_before_publication(project, monkeypatch, valid):
    fixture = ABOUT / "change"
    spec = fixture / "specs/features/about/spec.md"
    greeting = fixture / "specs/capabilities/greeting/spec.md"
    payload = {
        "graph": json.loads((ABOUT / "dependencies.draft.json").read_text()),
        "proposal": "# Proposal\n",
        "design": "# Design\n",
        "tasks": "- [ ] Implement About\n",
        "specs": [
            {"kind": "features", "name": "about" if valid else "wrong", "markdown": spec.read_text()},
            {"kind": "capabilities", "name": "greeting", "markdown": greeting.read_text()},
        ],
    }

    def generate(root, prompt, schema, *, designer, model):
        assert root == project
        assert designer == "copilot"
        assert model == "opus"
        assert "public contracts and acceptance scenarios\ntogether" in prompt
        assert "Return the full target graph along with proposal.md" in prompt
        assert "Add an about page" in prompt
        assert set(schema["required"]) == set(payload)
        return json.dumps(payload)

    monkeypatch.setattr(runner, "generate_design", generate)
    monkeypatch.setattr("sys.stdin", io.StringIO("Add an about page"))
    status, out, _ = run_cli(
        "design",
        "add-about",
        "--draft",
        "-",
        "--designer",
        "copilot",
        "--model",
        "sonnet",
        "--designer-model",
        "opus",
        "--json",
        cwd=project,
    )

    path = project / "openspec/changes/add-about"
    graph = project / "app/dependencies.draft.json"
    if valid:
        assert status == errors.OK
        assert json.loads(graph.read_text()) == payload["graph"]
        assert (path / "specs/features/about/spec.md").read_text() == spec.read_text()
        assert json.loads(out)["approval"]["approved"] is False
    else:
        assert status == errors.CHECK_FAILED
        assert not path.exists()
        assert not graph.exists()


def test_design_draft_does_not_replace_existing_changes(about_project, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("Replace the design"))
    status, out, _ = run_cli("design", "add-about", "--draft", "-", "--json", cwd=about_project)

    assert status == errors.USAGE
    assert "already exists" in json.loads(out)["errors"][0]


def test_design_generates_and_validates_a_structured_draft(about_project, monkeypatch):
    draft = about_project / "app/dependencies.draft.json"
    expected = json.loads(draft.read_text())
    draft.unlink()
    baseline = (about_project / "app/dependencies.json").read_bytes()
    monkeypatch.setattr("sys.stdin", io.StringIO("Reuse the shared UI layout for the About page."))

    def generate(root, prompt, schema, *, designer, model):
        assert root == about_project
        assert designer == "codex"
        assert model == "test-model"
        assert schema == DependencyGraph.model_json_schema()
        assert "Reuse the shared UI layout" in prompt
        assert '"name": "home"' in prompt
        assert "GET /about" in prompt
        assert "specs/features/about/spec.md" in prompt
        return json.dumps(expected)

    monkeypatch.setattr(runner, "generate_graph", generate)
    status, out, _ = run_cli(
        "design",
        "add-about",
        "--generate",
        "-",
        "--designer",
        "codex",
        "--model",
        "test-model",
        "--json",
        cwd=about_project,
    )

    assert status == errors.OK
    assert json.loads(out)["graph"] == json.loads(draft.read_text()) == expected
    assert (about_project / "app/dependencies.json").read_bytes() == baseline


@pytest.mark.parametrize("invalid", [{"name": "about", "requires": []}, {"name": "about", "dependencies": ["unknown"]}])
def test_generated_graph_cannot_bypass_validation(about_project, monkeypatch, invalid):
    draft = about_project / "app/dependencies.draft.json"
    original = draft.read_bytes()
    data = json.loads(original)
    data["features"][0] = invalid
    monkeypatch.setattr(runner, "generate_graph", lambda *args, **kwargs: json.dumps(data))
    brief = about_project / "brief.txt"
    brief.write_text("Design the About page.")
    status, out, _ = run_cli("design", "add-about", "--generate", "brief.txt", "--json", cwd=about_project)

    assert status == errors.CHECK_FAILED
    assert json.loads(out)["errors"][0] == "structured graph output: invalid module graph"
    assert draft.read_bytes() == original
