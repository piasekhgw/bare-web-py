import json

from bare_web_py import status


def test_follow_waits_for_a_complete_record_and_notices_a_new_run(tmp_path, monkeypatch):
    path = tmp_path / "add-about.jsonl"
    warnings = []
    first = status.Journal(path, "add-about", warnings.append)
    complete = json.dumps({"event": "phase", "run": first.run, "phase": "features"}).encode()
    with path.open("ab") as stream:
        stream.write(complete[:12])

    def finish_line(_seconds):
        with path.open("ab") as stream:
            stream.write(complete[12:] + b"\n")

    watcher = status.follow(path)
    try:
        assert next(watcher)["run"] == first.run
        monkeypatch.setattr(status.time, "sleep", finish_line)
        assert next(watcher)["phase"] == "features"
        second = status.Journal(path, "add-about", warnings.append)
        monkeypatch.setattr(status.time, "sleep", lambda _: None)
        assert next(watcher)["run"] == second.run
    finally:
        watcher.close()
    assert warnings == []


def test_snapshot_marks_an_abruptly_stopped_run(tmp_path, monkeypatch):
    path = tmp_path / "add-about.jsonl"
    status.Journal(path, "add-about", lambda _: None)
    monkeypatch.setattr(status, "_alive", lambda _: False)

    assert status.snapshot(path, "add-about")["status"] == "interrupted"


def test_status_preserves_task_telemetry_and_colors_only_the_text(tmp_path):
    path = tmp_path / "add-about.jsonl"
    journal = status.Journal(path, "add-about", lambda _: None)
    journal.emit(
        "task_finished",
        module="features/about",
        role="auditor",
        attempt=2,
        status="accepted",
        runner="claude",
        requested_model="sonnet",
        model="claude-sonnet",
        reasoning_effort="medium",
        usage={"input_tokens": 1200, "output_tokens": 80},
    )
    state = status.snapshot(path, "add-about")
    task = state["modules"]["features/about"]["tasks"]["auditor"]
    assert task["usage"] == {"input_tokens": 1200, "output_tokens": 80}
    assert task["model"] == "claude-sonnet"
    plain = "\n".join(status.render_snapshot(state))
    colored = "\n".join(status.render_snapshot(state, color=True))
    assert task["reasoning_effort"] == "medium"
    assert "model claude-sonnet (medium); tokens 1,200 in, 80 out" in plain
    assert "\x1b[" not in plain
    assert "\x1b[35mauditor" in colored
    assert "\x1b[32maccepted" in colored
    event = json.loads(path.read_text().splitlines()[-1])
    assert event["model"] == "claude-sonnet"
    assert "\x1b[" not in path.read_text()
    assert "tokens 1,200 in, 80 out" in status.render_event(event, color=True)


def test_missing_model_is_pending_only_during_the_task():
    event = {"module": "features/about", "role": "coder", "attempt": 1, "runner": "codex"}
    started = status.render_event({**event, "event": "task_started", "status": "running"})
    finished = status.render_event({**event, "event": "task_finished", "status": "failed"})
    assert started == "  features/about / coder (attempt 1): running [codex · awaiting model info]"
    assert finished == "  features/about / coder (attempt 1): failed [codex · model unavailable; tokens unavailable]"
