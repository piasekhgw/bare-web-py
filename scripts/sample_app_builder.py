"""Builds sample_app/: the project template, with the bare-py project in the
repository next to it as the dev dependency.

Shared by `uv run scripts/sample_app.py generate` and the drift test
(tests/test_sample_app.py).
"""

from pathlib import Path

from bare.project_generator import ProjectGenerator

# Local state and build output: not generated from the template.
IGNORED = {
    "uv.lock",
    ".venv",
    ".bare",
    "static",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".coverage",
    "zap-report.html",
}


def build(destination: Path) -> None:
    ProjectGenerator(name="sample_app", destination=destination, bare_path="..").generate()


def files(root: Path) -> set[str]:
    """Relative paths of the generated files under root."""
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and not IGNORED & set(path.relative_to(root).parts)
    }
