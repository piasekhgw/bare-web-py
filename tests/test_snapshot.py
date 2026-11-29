import pytest

from bare_web_py import snapshot


def test_resumes_after_interruption_during_publication(tmp_path, monkeypatch):
    root, base, result = (tmp_path / name for name in ("project", "baseline", "final"))
    for directory in (root, base, result):
        directory.mkdir()
        (directory / "a.txt").write_text("new" if directory == result else "original")
        (directory / "b.txt").write_text("new" if directory == result else "original")

    apply = snapshot._apply

    def interrupt(destination, source, exists):
        if destination.name == "b.txt":
            raise KeyboardInterrupt
        apply(destination, source, exists)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(snapshot, "_apply", interrupt)
        snapshot.publish(root, base, result)

    assert (root / "a.txt").read_text() == "new"
    assert (root / "b.txt").read_text() == "original"
    snapshot.recover_publication(root, base, result)

    assert snapshot.manifest(root) == snapshot.manifest(base)
    snapshot.publish(root, base, result)
    assert snapshot.manifest(root) == snapshot.manifest(result)
