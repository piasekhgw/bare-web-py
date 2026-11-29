"""Copy, fingerprint and publish file-based implementation baselines."""

import hashlib
import json
import os
import shutil
import stat
from collections.abc import Iterable
from pathlib import Path
from tempfile import NamedTemporaryFile

from bare_web_py.errors import ToolError

_EXCLUDED = {
    ".git",
    ".bare",
    ".venv",
    ".env",
    ".agents",
    ".claude",
    ".codex",
    ".github",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".coverage",
    "node_modules",
    ".DS_Store",
}


def manifest(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    if not root.exists():
        return files
    for folder, directories, names in os.walk(root):
        directory = Path(folder)
        directories[:] = sorted(name for name in directories if not _ignored(name))
        for name in [*directories, *sorted(names)]:
            if _ignored(name):
                continue
            path = directory / name
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise ToolError(f"snapshot requires regular files: {path.relative_to(root)}")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            files[path.relative_to(root).as_posix()] = f"{stat.S_IMODE(mode):o}:{digest}"
    return files


def _ignored(name: str) -> bool:
    return name in _EXCLUDED or name.startswith((".env.", ".coverage."))


def fingerprint(files: dict[str, str]) -> str:
    inputs = {
        name: digest
        for name, digest in files.items()
        if not (name.startswith("openspec/changes/") and name.endswith("/tasks.md"))
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def copy(source: Path, target: Path, paths: Iterable[str]) -> None:  # noqa: A001
    target.mkdir(parents=True, exist_ok=True)
    for relative in paths:
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, destination)


def changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def replace_subtrees(source: Path, target: Path, paths: Iterable[str]) -> None:
    for relative in paths:
        destination = target / relative
        if destination.exists():
            shutil.rmtree(destination)
        origin = source / relative
        if origin.is_dir():
            copy(origin, destination, manifest(origin))


def publish(root: Path, base: Path, result: Path) -> None:
    """Publish checked output without replacing edits to files changed since the snapshot."""
    original, output = manifest(base), manifest(result)
    changed = changes(original, output)
    conflicts = [name for name in changed if _obstructed(root, name) or _file_state(root / name) != original.get(name)]
    if conflicts:
        raise ToolError("working files changed since the snapshot; the verified result was retained", details=conflicts)
    journal = result.parent / "publishing"
    journal.touch(exist_ok=False)
    try:
        for name in changed:
            if _obstructed(root, name) or _file_state(root / name) != original.get(name):
                raise ToolError(f"{name} changed while publishing; the verified result was retained")
            _apply(root / name, result / name, name in output)
    except (OSError, ToolError) as error:
        recover_publication(root, base, result)
        if isinstance(error, OSError):
            raise ToolError(f"cannot publish verified result: {error}") from None
        raise
    journal.unlink()
    for name in reversed(changed):
        if name not in output:
            directory = (root / name).parent
            while directory != root:
                try:
                    directory.rmdir()
                except OSError:
                    break
                directory = directory.parent


def recover_publication(root: Path, base: Path, result: Path) -> None:
    """Roll back an interrupted multi-file publication before resuming."""
    journal = result.parent / "publishing"
    if not journal.exists():
        return
    original, output = manifest(base), manifest(result)
    for name in changes(original, output):
        path = root / name
        if _obstructed(root, name):
            continue
        if _file_state(path) == output.get(name):
            _apply(path, base / name, name in original)
    journal.unlink()


def _obstructed(root: Path, name: str) -> bool:
    path = root / name
    for parent in path.parents:
        if parent == root:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            return True
    return path.is_symlink() or (path.exists() and not path.is_file())


def _file_state(path: Path) -> str | None:
    if not path.is_file() or path.is_symlink():
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"{stat.S_IMODE(path.stat().st_mode):o}:{digest}"


def _apply(destination: Path, source: Path, exists: bool) -> None:
    if not exists:
        destination.unlink(missing_ok=True)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        path = Path(temporary.name)
    try:
        shutil.copy2(source, path)
        path.replace(destination)
    finally:
        path.unlink(missing_ok=True)
