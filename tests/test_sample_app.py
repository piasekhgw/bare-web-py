import filecmp
from pathlib import Path

import sample_app_builder
from sample_app_builder import files

SAMPLE_APP_DIR = Path(__file__).parent.parent / "sample_app"


def test_sample_app_matches_template(tmp_path):
    """sample_app/ is the committed output of the template; a change made only
    there (or only in the template) fails here. Port the change to
    src/bare/template/, then run `uv run scripts/sample_app.py generate`."""
    expected = tmp_path / "sample_app"
    sample_app_builder.build(expected)

    expected_files, actual_files = files(expected), files(SAMPLE_APP_DIR)
    assert sorted(actual_files - expected_files) == [], "files in sample_app/ the template does not generate"
    assert sorted(expected_files - actual_files) == [], "generated files missing from sample_app/"
    differing = [
        name
        for name in sorted(expected_files)
        if not filecmp.cmp(expected / name, SAMPLE_APP_DIR / name, shallow=False)
    ]
    assert differing == [], "files in sample_app/ that differ from the template"
