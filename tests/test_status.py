import json

from bare import status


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
