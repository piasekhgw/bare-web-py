"""`bare-web-py` command line interface.

Commands accept --json: one JSON object on stdout (JSONL for status --watch)
({"ok", "command", "exit_code", ..., "errors"}) with progress on stderr.
Exit codes are stable (bare_web_py.errors): 0 ok, 1 checks or validation failed,
2 usage, 3 approval, 4 environment (tools, git state), 5 implementation.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, TextIO

from bare_web_py import checker, draft, errors, initializer, runner, status
from bare_web_py import design as designs
from bare_web_py import graph as graphs
from bare_web_py.approval import Approvals
from bare_web_py.errors import ApprovalError, BareError, UsageError, ValidationError
from bare_web_py.openspec import OpenSpec
from bare_web_py.project import DRAFT_GRAPH_PATH, find_project
from bare_web_py.scheduler import Implementation

DESCRIPTION = "Spec-driven development of modular FastAPI applications: design and implement."
EPILOG = """\
workflow:
  bare-web-py design <change-id>      validate a change designed with the bare-web-py-design skill; prints its plan
  bare-web-py implement <change-id>   record approval, then run or resume implementation
"""


class CLI:
    def __init__(
        self,
        *,
        out: TextIO = sys.stdout,
        err: TextIO = sys.stderr,
        cwd: Path | None = None,
        openspec_factory: Callable[[Path], OpenSpec] = OpenSpec,
        runners_factory: Callable[[Path, str | None, str | None, dict[str, str]], runner.Runners] = runner.configured,
        command_runner: checker.Runner | None = None,
        approvals_factory: Callable[..., Approvals] = Approvals,
        is_interactive: Callable[[], bool] = lambda: sys.stdin.isatty() and sys.stdout.isatty(),
        prompt: Callable[[str], str] = input,
    ):
        self.out = out
        self.err = err
        self.cwd = Path(cwd or Path.cwd())
        self.openspec_factory = openspec_factory
        self.runners_factory = runners_factory
        self.command_runner = command_runner
        self.approvals_factory = approvals_factory
        self.is_interactive = is_interactive
        self.prompt = prompt
        self.json = False

    def run(self, argv: list[str]) -> int:
        parser = _parser()
        try:
            args = parser.parse_args(argv)
        except SystemExit as exit:
            return int(exit.code or 0)
        self.json = bool(getattr(args, "json", False))
        if args.command is None:
            parser.print_help(self.out)
            return errors.OK
        if args.command == "version":
            self._puts(version("bare-web-py"))
            return errors.OK
        try:
            data, exit_code = getattr(self, "_" + args.command)(args)
        except BareError as error:
            self._finish(args.command, error.exit_code, {}, [str(error), *error.details])
            return error.exit_code
        if not (args.command == "status" and args.watch and self.json):
            self._finish(args.command, exit_code, data, [])
        return exit_code

    # -- commands ----------------------------------------------------------------

    def _init(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        if args.tools is None:
            if not self.is_interactive():
                raise UsageError("--tools is required when not interactive (claude, codex, copilot)")
            args.tools = self.prompt("Coding agents (comma-separated: claude, codex, copilot) [claude]: ") or "claude"
        data = initializer.initialize(
            (self.cwd / args.path).resolve(),
            tools=initializer.parse_tools(args.tools),
            name=args.name,
            models={
                key: value
                for key in ("model", *(f"{role}_model" for role in runner.MODEL_ROLES))
                if (value := getattr(args, key)) is not None
            },
            bare_path=args.bare_web_py_path,
            openspec_factory=self.openspec_factory,
            out=self._progress,
        )
        if not self.json:
            self._puts("Next steps:\n" + "\n".join(f"  {step}" for step in data["next"]))  # pyright: ignore[reportGeneralTypeIssues]
        return data, errors.OK

    def _tools(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        project = find_project(self.cwd.resolve())
        data = initializer.add_tool(project.root, args.tool, openspec_factory=self.openspec_factory)
        if not self.json:
            self._puts(f"Added {args.tool}." if data["added"] else f"{args.tool} is already enabled.")
        return data, errors.OK

    def _design(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        generates = args.draft is not None or args.generate is not None
        if not generates:
            for flag in ("designer", "model", "designer_model"):
                if getattr(args, flag) is not None:
                    raise UsageError(f"--{flag.replace('_', '-')} requires --generate or --draft")
        if args.schema:
            if args.change_id is not None:
                raise UsageError("--schema does not take a change ID")
            schema = graphs.DependencyGraph.model_json_schema()
            if not self.json:
                self._puts(json.dumps(schema, indent=2))
            return {"schema": schema}, errors.OK
        source = next((source for source in (args.draft, args.generate, args.dependencies) if source is not None), None)
        if source is not None and args.change_id is None:
            raise UsageError("--draft, --generate and --dependencies require a change ID")
        project = find_project(self.cwd)
        context = designs.context(project)
        if args.change_id is None:
            if configured_model := runner.designer_model(project.root):
                context["designer_model"] = configured_model
            if not self.json:
                self._puts(json.dumps(context, indent=2))
            return {"context": context}, errors.OK
        target = None
        design = None
        if source is not None:
            if args.draft is None:
                project.require_change(args.change_id)
            try:
                submitted = sys.stdin.read() if source == "-" else (self.cwd / source).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                raise ValidationError(f"cannot read design input from {source}: {error}") from None
            selected_model = args.designer_model if args.designer_model is not None else args.model
            if args.draft is not None:
                design = draft.prepare(
                    project,
                    args.change_id,
                    submitted,
                    openspec_factory=self.openspec_factory,
                    designer=args.designer,
                    model=selected_model,
                )
                context = designs.context(project)
            elif args.generate is not None:
                prompt = designs.graph_prompt(project, args.change_id, submitted)
                submitted = runner.generate_graph(
                    project.root,
                    prompt,
                    graphs.DependencyGraph.model_json_schema(),
                    designer=args.designer,
                    model=selected_model,
                )
                target = graphs.parse(submitted, source="structured graph output")
            else:
                target = graphs.parse(submitted, source="stdin" if source == "-" else source)
        if design is None:
            design = designs.validate(project, self.openspec_factory(project.root), args.change_id, target=target)
        if target is not None:
            previous = project.draft_graph_path
            path = project.root / DRAFT_GRAPH_PATH
            serialized = design.target.dumps().encode("utf-8")
            try:
                if path.is_symlink() or not path.is_file() or path.read_bytes() != serialized:
                    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                        temporary_path = Path(temporary.name)
                        try:
                            temporary.write(serialized)
                            temporary.close()
                            if previous != path:
                                if previous.is_symlink():
                                    raise ValidationError(f"{previous}: draft graph must be a regular file")
                                os.link(previous, path)
                                try:
                                    previous.unlink()
                                except OSError:
                                    path.unlink()
                                    raise
                            temporary_path.replace(path)
                        finally:
                            temporary_path.unlink(missing_ok=True)
            except OSError as error:
                raise ValidationError(f"cannot write {path}: {error}") from None
            context = designs.context(project)
        approval = self.approvals_factory(project).status(args.change_id)
        plan = design.plan.to_json()
        if not self.json:
            self._print_plan(args.change_id, plan, approval)
        return {
            "change": args.change_id,
            "valid": True,
            "context": context,
            "graph": design.target.to_json(),
            "plan": plan,
            "approval": approval,
            "next": f"bare-web-py implement {args.change_id}",
        }, errors.OK

    def _implement(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        project = find_project(self.cwd)
        approvals = self.approvals_factory(project)

        def request_approval(design: designs.Design, reason: ApprovalError) -> None:
            self._print_plan(design.change_id, design.plan.to_json(), None)
            self._progress(str(reason))
            approval = approvals.approve(design.change_id, out=self._progress)
            self._progress(
                f"Approved {design.change_id} for snapshot {approval.baseline[:12]}. Starting implementation."
            )

        implementation = Implementation(
            project,
            openspec=self.openspec_factory(project.root),
            runners=self.runners_factory(
                project.root,
                args.model,
                args.runner,
                {role: model for role in runner.ROLES if (model := getattr(args, f"{role}_model")) is not None},
            ),
            approvals=approvals,
            request_approval=request_approval,
            command_runner=self.command_runner,
            out=self._progress,
            max_attempts=args.max_attempts,
            jobs=args.jobs,
        )
        result = implementation.run(args.change_id)
        return result, errors.OK

    def _check(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        project = find_project(self.cwd)
        openspec = self.openspec_factory(project.root)
        if args.change:
            design = designs.validate(project, openspec, args.change)
            graph, specs = design.target, design.specs
        else:
            graph, specs = graphs.load(project.graph_path), openspec.specs()
        if args.module is not None and args.module not in graph.modules:
            raise UsageError(f"unknown module {args.module!r}: one of {', '.join(sorted(graph.modules))}")
        result = checker.run(
            project.root,
            graph,
            args.module,
            specs=specs,
            out=self.err if self.json else self.out,
            runner=self.command_runner,
        )
        return {"module": args.module, **result.to_json()}, errors.OK if result.passed else errors.CHECK_FAILED

    def _status(self, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
        project = find_project(self.cwd)
        path = status.event_path(project, args.change_id)
        color = args.color == "always" or (
            args.color == "auto"
            and self.out.isatty()
            and not os.environ.get("NO_COLOR")
            and os.environ.get("TERM") != "dumb"
        )
        if args.watch:
            if not self.json and not path.is_file():
                self._puts(f"Waiting for {args.change_id}. Press Ctrl+C to stop watching.")
            try:
                for event in status.follow(path):
                    line = (
                        json.dumps(event, ensure_ascii=False) if self.json else status.render_event(event, color=color)
                    )
                    if line is not None:
                        print(line, file=self.out, flush=True)
            except KeyboardInterrupt:
                pass
            return {}, errors.OK
        state = status.snapshot(path, args.change_id)
        if not self.json:
            for line in status.render_snapshot(state, color=color):
                self._puts(line)
        return state, errors.OK

    # -- output ------------------------------------------------------------------

    def _print_plan(self, change_id: str, plan: dict[str, Any], approval: dict[str, Any] | None) -> None:
        lines = [f"Change {change_id} is valid."]
        for key in ("added", "changed", "removed", "recheck"):
            if plan[key]:
                lines.append(f"  {key}: {', '.join(plan[key])}")
        for level in plan["levels"]:
            lines.append(f"  capabilities level {level['level']}: {', '.join(level['modules'])}")
        if plan["features"]:
            lines.append(f"  features: {', '.join(plan['features'])}")
        if approval is not None:
            if approval["approved"]:
                lines.append(f"Approved. Next: bare-web-py implement {change_id}")
            else:
                lines.append(f"Not approved: {approval['reason']}")
                lines.append(
                    f"Next: review the change and run `bare-web-py implement {change_id}` to start implementation."
                )
        self._progress("\n".join(lines))

    def _progress(self, text: str) -> None:
        print(text, file=self.err if self.json else self.out, flush=True)

    def _puts(self, text: str) -> None:
        print(text, file=self.out)

    def _finish(self, command: str, exit_code: int, data: dict[str, Any], problems: list[str]) -> None:
        if self.json:
            result = {"ok": exit_code == errors.OK, "command": command, "exit_code": exit_code, **data}
            result["errors"] = problems
            print(json.dumps(result, indent=2, default=str), file=self.out)
        elif problems:
            print(f"bare-web-py {command}: {problems[0]}", file=self.err)
            for problem in problems[1:]:
                print(f"  - {problem}", file=self.err)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bare-web-py", description=DESCRIPTION, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    def command(name: str, help: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help, description=help)
        sub.add_argument("--json", action="store_true", help="print one JSON result on stdout")
        return sub

    init = command("init", "create an application from the template, initialize OpenSpec and install the skills")
    init.add_argument("path", nargs="?", default=".", help="an empty directory (default: the current one)")
    init.add_argument("--tools", help="coding agents: claude, codex, copilot (comma-separated)")
    init.add_argument("--name", help="the project name (default: the directory name)")
    init.add_argument("--bare-web-py-path", help="use a local bare-web-py checkout as the dev dependency")
    _model_arguments(init, runner.MODEL_ROLES, "default model for all roles in this project")

    tools = command("tools", "manage coding-agent integrations in an existing application")
    tool_commands = tools.add_subparsers(dest="tool_command", required=True)
    add_tool = tool_commands.add_parser("add", help="enable another coding-agent integration")
    add_tool.add_argument("tool", choices=initializer.TOOL_ORDER)
    add_tool.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print one JSON result")

    design = command("design", "design context; with a change id: validate the change and print its plan")
    design.add_argument("change_id", nargs="?")
    design_input = design.add_mutually_exclusive_group()
    design_input.add_argument("--schema", action="store_true", help="print the dependency graph JSON Schema")
    design_input.add_argument(
        "--dependencies", metavar="FILE", help="submit a target dependency graph (use - for stdin)"
    )
    design_input.add_argument(
        "--generate", metavar="BRIEF", help="generate a structured target graph from a design brief (use - for stdin)"
    )
    design_input.add_argument(
        "--draft", metavar="BRIEF", help="design the graph and OpenSpec artifacts for a new change (use - for stdin)"
    )
    design.add_argument("--designer", choices=runner.PRESETS, help="agent CLI for design generation")
    _model_arguments(design, ("designer",), "model for design generation")

    implement = command("implement", "record developer approval, then implement or resume the change")
    implement.add_argument("change_id")
    implement.add_argument("--runner", choices=runner.PRESETS, help="use an agent enabled for this project")
    _model_arguments(implement, runner.ROLES, "default model for coder and auditor in this run")
    implement.add_argument("--jobs", type=int, default=None, help="parallel module tasks (default: up to 4)")
    implement.add_argument("--max-attempts", type=int, default=3, help="coder attempts per module (default: 3)")

    status = command("status", "show implementation progress across coding agents")
    status.add_argument("change_id")
    status.add_argument("--color", choices=("auto", "always", "never"), default="auto", help="terminal colors")
    status.add_argument(
        "--watch", action="store_true", help="follow live events until interrupted (--json emits JSONL)"
    )

    check = command("check", "the deterministic checks of the application or one module")
    check.add_argument("module", nargs="?", help="a module ID, e.g. features/notes")
    check.add_argument("--change", help="check against a change's target graph and effective specs")

    commands.add_parser("version", help="print the bare-web-py version")
    return parser


def _model_arguments(parser: argparse.ArgumentParser, roles: tuple[str, ...], shared_help: str) -> None:
    parser.add_argument("--model", metavar="MODEL", type=_model_id, help=shared_help)
    for role in roles:
        parser.add_argument(
            f"--{role}-model", metavar="MODEL", type=_model_id, help=f"model ID or alias for the {role}"
        )


def _model_id(value: str) -> str:
    if not value.strip() or not value.isprintable() or "{prompt}" in value:
        raise argparse.ArgumentTypeError("expected a nonempty model ID or alias")
    return value


def main(argv: list[str] | None = None) -> int:
    return CLI().run(sys.argv[1:] if argv is None else argv)
