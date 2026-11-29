import subprocess
from pathlib import PurePosixPath

from bare_web_py.checker import steps
from bare_web_py.containers import PROJECT, Docker


def test_local_cli_parent_mount_keeps_project_mount_point(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    (project / "pyproject.toml").write_text('[tool.uv.sources]\nbare-web-py = { path = ".." }\n')
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "bare-web-py"\n')
    (tmp_path / "src/bare_web_py").mkdir(parents=True)
    docker = Docker(tmp_path / "state", project, project)

    docker._copy_local_cli()

    assert docker.package_mount is not None
    source, target = docker.package_mount
    assert target == str(PurePosixPath(PROJECT).parent)
    mount_point = source / PurePosixPath(PROJECT).relative_to(target)
    assert mount_point.is_dir()
    assert not list(mount_point.iterdir())
    assert (source / "src/bare_web_py").is_dir()


def test_worker_sync_prepares_project_and_semgrep_interpreters(tmp_path, monkeypatch):
    project = tmp_path / "sample"
    project.mkdir()
    files = {
        "pyproject.toml": '[project]\nrequires-python = ">=3.15"\n',
        ".python-version": "3.15\n",
        "uv.lock": 'version = 1\nrequires-python = ">=3.15"\n',
    }
    for name, content in files.items():
        (project / name).write_text(content)
    state = tmp_path / "state"
    state.mkdir()
    docker = Docker(state, project, project)
    calls = []

    def run(command, cwd, env, *, sync):
        calls.append(command)
        assert cwd == state / "bootstrap"
        assert sync
        assert {name: (cwd / name).read_text() for name in files} == files
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(docker, "run", run)

    docker._sync()

    semgrep = next(step.command for step in steps() if step.name == "semgrep")
    interpreter = semgrep[semgrep.index("--python") + 1]
    assert calls == [
        ["uv", "sync", "--locked", "--no-editable"],
        ["uv", "python", "install", interpreter],
    ]
