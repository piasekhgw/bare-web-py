"""Every module template is a FastAPI module (router.py, service.py, schemas.py)
that ships its specification (app/<name>/AGENTS.md, rule 9 in the Host
template's AGENTS.md), and the specification names its whole public API."""

import ast
import re

from bare import module_installer
from bare.module_installer import MIGRATIONS_DIR, TEMPLATES_DIR

MODULE_FILES = ("AGENTS.md", "__init__.py", "router.py", "service.py", "schemas.py")


def public_functions(source: str) -> list[str]:
    """Top-level functions without a leading underscore."""
    return [
        node.name
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith("_")
    ]


def test_every_module_has_a_specification():
    for module in module_installer.available():
        for name in MODULE_FILES:
            assert (TEMPLATES_DIR / module / name).is_file(), f"{module} has no {name}"


def test_specification_names_every_public_function():
    for module in module_installer.available():
        spec = (TEMPLATES_DIR / module / "AGENTS.md").read_text()
        path = TEMPLATES_DIR / module / "service.py"
        for function in public_functions(path.read_text()):
            name = f"{module}.service.{function}"
            assert re.search(rf"`{re.escape(name)}(?!\w)", spec), f"{module}/AGENTS.md does not mention {name}"


def test_every_template_migration_has_revision_placeholders():
    for module in module_installer.available():
        for path in (TEMPLATES_DIR / module).rglob(f"{MIGRATIONS_DIR}/*.py"):
            content = path.read_text()
            assert content.count(module_installer.REVISION_PLACEHOLDER) == 1, path
            assert content.count(module_installer.DOWN_REVISION_PLACEHOLDER) == 1, path
