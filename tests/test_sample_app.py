import filecmp
from pathlib import Path

import sample_app_builder

SAMPLE_APP_DIR = Path(__file__).parent.parent / "sample_app"
# Local state and build output: not generated from the templates.
IGNORED = {"uv.lock", ".venv", "static", "__pycache__", ".pytest_cache"}


def files(root: Path) -> set[str]:
    return {
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and not IGNORED & set(path.relative_to(root).parts)
    }


def test_sample_app_matches_templates(tmp_path):
    """sample_app/ is the committed output of the templates; a change made only
    there (or only in the templates) fails here. Port the change to
    src/bare/templates/, then run
    `uv run scripts/sample_app.py generate`."""
    expected = tmp_path / "sample_app"
    sample_app_builder.build(expected)

    expected_files, actual_files = files(expected), files(SAMPLE_APP_DIR)
    assert sorted(actual_files - expected_files) == [], "files in sample_app/ the templates do not generate"
    assert sorted(expected_files - actual_files) == [], "generated files missing from sample_app/"
    differing = [name for name in sorted(expected_files) if not filecmp.cmp(expected / name, SAMPLE_APP_DIR / name, shallow=False)]
    assert differing == [], "files in sample_app/ that differ from the templates"
