"""Builds sample_app/: `bare new` plus available modules.

Shared by `uv run scripts/sample_app.py generate` and the drift test
(tests/test_sample_app.py). Fixed install times keep migration file names
deterministic.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from bare import module_installer
from bare.module_installer import ModuleInstaller
from bare.project_generator import ProjectGenerator

BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)
MODULE_OWNERS: dict[str, str] = {}


def build(destination: Path) -> None:
    ProjectGenerator(name="sample_app", destination=destination, bare_path="..").generate()
    time = BASE_TIME
    for name in module_installer.available():
        ModuleInstaller(name=name, owner=MODULE_OWNERS.get(name), project_root=destination, time=time).install()
        time += timedelta(minutes=1)
