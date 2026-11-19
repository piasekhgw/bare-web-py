"""`bare` command line interface."""

import sys
from importlib.metadata import version
from pathlib import Path
from typing import TextIO

from bare import module_installer, project_generator
from bare.module_installer import ModuleInstaller
from bare.project_generator import ProjectGenerator

USAGE = """\
Usage: bare <command> [options]

Commands:
  new <project_name> [--bare-path PATH]   Scaffold a new bare-py project
  add <module> [--owner TABLE]            Install a module into the project in the current directory
                                          (--owner: the table its rows belong to, if it has one)
  list                                    List installable modules
  version                                 Print the bare-py version
  help                                    Show this message
"""


class UsageError(Exception):
    pass


class CLI:
    def __init__(
        self,
        *,
        out: TextIO = sys.stdout,
        err: TextIO = sys.stderr,
        cwd: Path | None = None,
        modules_dir: Path = module_installer.TEMPLATES_DIR,
    ):
        self.out = out
        self.err = err
        self.cwd = Path(cwd or Path.cwd())
        self.modules_dir = modules_dir

    def run(self, argv: list[str]) -> int:
        command, *args = argv or [None]
        match command:
            case "new":
                return self._new_project(args)
            case "add":
                return self._add_module(args)
            case "list":
                return self._list(self.out)
            case "version" | "--version" | "-v":
                self._puts(version("bare-py"))
                return 0
            case None | "help" | "--help" | "-h":
                self._puts(USAGE, end="")
                return 0
            case _:
                self._puts(f"Unknown command: {command}\n\n{USAGE}", io=self.err, end="")
                return 1

    def _new_project(self, args: list[str]) -> int:
        try:
            bare_path, names = _option(args, "--bare-path")
            if len(names) != 1:
                raise UsageError("expected exactly one project name")
            name = names[0]
            ProjectGenerator(name=name, destination=self.cwd / name, bare_path=bare_path).generate()
        except (UsageError, project_generator.Error) as error:
            self._puts(f"bare new: {error}", io=self.err)
            return 1

        self._puts(
            f"Created {name}/\n\n"
            "Next steps:\n"
            f"  cd {name}\n"
            "  uv sync\n"
            f"  createdb {name.replace('-', '_')}_development\n"
            "  uv run alembic upgrade head\n"
            "  TAILWINDCSS_VERSION=v4.3.5 uv run tailwindcss -i app/ui/app.css -o static/app.css --minify\n"
            "  uv run fastapi dev"
        )
        return 0

    def _add_module(self, args: list[str]) -> int:
        try:
            owner, names = _option(args, "--owner")
        except UsageError as error:
            self._puts(f"bare add: {error}", io=self.err)
            return 1
        if len(names) != 1:
            names_available = module_installer.available(self.modules_dir)
            self._puts("Usage: bare add <module> [--owner TABLE]", io=self.err)
            self._puts(f"Available modules: {', '.join(names_available) or 'none yet'}", io=self.err)
            return 1
        return self._install(name=names[0], owner=owner)

    def _install(self, *, hint=None, **options) -> int:
        try:
            created = ModuleInstaller(**options, project_root=self.cwd, templates_dir=self.modules_dir).install()
        except module_installer.Error as error:
            self._puts(f"bare add: {error}", io=self.err)
            return 1
        for path in created:
            self._puts(f"create {path}")
        self._puts("\nNext steps:")
        if hint and (line := hint(created)):
            self._puts(line)
        self._puts("  uv run alembic upgrade head")
        self._puts("  uv run pytest")
        return 0

    def _list(self, io: TextIO) -> int:
        self._puts("Available modules (bare add <module>):", io=io)
        for name in module_installer.available(self.modules_dir):
            self._puts(f"  {name}{self._installed_mark(name=name)}", io=io)
        return 0

    def _installed_mark(self, **options) -> str:
        installer = ModuleInstaller(**options, project_root=self.cwd, templates_dir=self.modules_dir)
        return " [installed]" if installer.installed() else ""

    def _puts(self, text: str, *, io: TextIO | None = None, end: str = "\n") -> None:
        print(text, file=io or self.out, end=end)


def _option(args: list[str], option: str) -> tuple[str | None, list[str]]:
    value, rest = None, []
    iterator = iter(args)
    for arg in iterator:
        if arg == option:
            value = next(iterator, None)
            if value is None:
                raise UsageError(f"missing argument: {option}")
        elif arg.startswith(f"{option}="):
            value = arg.removeprefix(f"{option}=")
        elif arg.startswith("-"):
            raise UsageError(f"invalid option: {arg}")
        else:
            rest.append(arg)
    return value, rest


def main(argv: list[str] | None = None) -> int:
    return CLI().run(sys.argv[1:] if argv is None else argv)
