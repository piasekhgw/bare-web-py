"""Copies the project template (src/bare_web_py/template/) into a new directory (`bare-web-py init`)."""

import re
from pathlib import Path

TEMPLATE_DIR = Path(__file__).parent / "template"
NAME_FORMAT = re.compile(r"\A[a-z][a-z0-9_-]*\Z")
# Never part of a template, even if a tool left them in the source tree.
IGNORED = re.compile(r"(\A|/)(__pycache__/|\.DS_Store\Z)|\.pyc\Z")


class Error(Exception):
    pass


def template_files(template_dir: Path = TEMPLATE_DIR) -> list[str]:
    """Relative paths (with "/") of every file of a template, including dotfiles."""
    return sorted(
        relative
        for path in template_dir.rglob("*")
        if path.is_file() and not IGNORED.search(relative := path.relative_to(template_dir).as_posix())
    )


class ProjectGenerator:
    """Files are copied verbatim; the only substitutions are the explicit ones in `_render`.

    bare_path: point the generated pyproject.toml at a local bare-web-py checkout
    (for developing against a local bare-web-py checkout).
    tools: the agent integrations selected by `bare-web-py init`, if applicable.
    runner, auditor: the [tool.bare-web-py] coding agents of `bare-web-py implement`.
    """

    def __init__(
        self,
        *,
        name: str,
        destination: Path,
        bare_path: str | None = None,
        tools: list[str] | None = None,
        models: dict[str, str] | None = None,
        runner: str = "claude",
        auditor: str | None = None,
    ):
        self.name = name
        self.destination = Path(destination)
        self.bare_path = bare_path
        self.tools = tools
        self.models = models or {}
        self.runner = runner
        self.auditor = auditor or runner

    def generate(self) -> None:
        if not NAME_FORMAT.match(self.name):
            raise Error(
                f"Invalid project name {self.name!r}: use lowercase letters, digits, '_' or '-', starting with a letter"
            )
        if self.destination.exists() and any(p.name != ".git" for p in self.destination.iterdir()):
            raise Error(f"{self.destination} already exists and is not empty")

        for relative in template_files():
            target = self.destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            content = (TEMPLATE_DIR / relative).read_text()
            target.write_text(self._render(relative, content))

    def _render(self, relative: str, content: str) -> str:
        match relative:
            case "app/capabilities/database/config.py":
                return _substitute(relative, content, r'^NAME = ".*"$', f'NAME = "{self.name}"')
            case "app/capabilities/ui/layout.py":
                return _substitute(relative, content, r'^APP_NAME = ".*"$', f'APP_NAME = "{self.name}"')
            case "pyproject.toml":
                content = _substitute(relative, content, r'^name = ".*"$', f'name = "{self.name}"')
                content = _substitute(relative, content, r'^runner = ".*"$', f"runner = {_toml_string(self.runner)}")
                content = _substitute(relative, content, r'^auditor = ".*"$', f"auditor = {_toml_string(self.auditor)}")
                settings = ["[tool.bare-web-py]"]
                if self.tools is not None:
                    tools = ", ".join(_toml_string(tool) for tool in self.tools)
                    settings.append(f"tools = [{tools}]")
                settings.extend(f"{key} = {_toml_string(model)}" for key, model in self.models.items())
                content = _substitute(relative, content, r"^\[tool\.bare-web-py\]$", "\n".join(settings))
                if self.bare_path is None:
                    return content
                source = (
                    f"[tool.uv.sources]\nbare-py = {{ path = {_toml_string(self.bare_path)}, editable = true }}\n\n"
                )
                return _substitute(relative, content, r"^\[tool\.uv\]$", f"{source}[tool.uv]")
            case _:
                return content


def _substitute(relative: str, content: str, pattern: str, replacement: str) -> str:
    """Fails loudly if a template no longer contains the expected line."""
    regex = re.compile(pattern, re.MULTILINE)
    if not regex.search(content):
        raise Error(f"Template {relative} no longer matches {pattern!r}")
    return regex.sub(lambda _: replacement, content, count=1)


def _toml_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
