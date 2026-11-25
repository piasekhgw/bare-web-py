"""sample_app/ tasks:

uv run scripts/sample_app.py generate   Regenerate sample_app/ from src/bare/template/
                                        (keeps uv.lock, .venv/ and build output; removes
                                        files the template no longer generates)
uv run scripts/sample_app.py test       Run sample_app's own test suite (needs PostgreSQL)
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import sample_app_builder

SAMPLE_APP_DIR = Path(__file__).parent.parent / "sample_app"


def generate() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp) / "sample_app"
        sample_app_builder.build(staging)
        if SAMPLE_APP_DIR.exists():
            for relative in sample_app_builder.files(SAMPLE_APP_DIR) - sample_app_builder.files(staging):
                (SAMPLE_APP_DIR / relative).unlink()
                print(f"Removed sample_app/{relative}")
            for path in sorted(SAMPLE_APP_DIR.rglob("*"), reverse=True):
                if path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
        shutil.copytree(staging, SAMPLE_APP_DIR, dirs_exist_ok=True)
    print("Regenerated sample_app/")


def test() -> int:
    # sample_app has its own virtual environment, not this project's.
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    return subprocess.run(["uv", "run", "pytest"], cwd=SAMPLE_APP_DIR, env=env).returncode


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["generate"]:
            generate()
        case ["test"]:
            sys.exit(test())
        case _:
            sys.exit(__doc__)
