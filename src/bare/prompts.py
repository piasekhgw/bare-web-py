"""Prompts of the fresh-context tester, coder and auditor tasks of `bare implement`.

Every agent writes its result as JSON to .bare/result.json in its workspace;
bare validates the workspace diff against the task's write scope itself, so
the prompts state the rules but are not the security boundary.
"""

import json

from bare.graph import Architecture, Module
from bare.specs import Spec

RESULT_FILE = ".bare/result.json"
_SYMBOL_KINDS = {"routes": "aggregated FastAPI router", "scheduled_jobs": "scheduled job"}

COMMON = """\
You work on module `{module}` ({type}) of change `{change}` in an isolated workspace of a bare-py
application. Read AGENTS.md (the architecture, contract and quality rules) first. You have fresh context:
use only what this task gives you and what is in the workspace.

Module node (openspec/changes/{change}/architecture.json):
{node}

Effective approved spec of {module} (main spec with the change's delta specs applied):
{spec}

Direct dependencies and their public contracts (import exactly these public symbols; their specs are in
openspec/specs/<id>/spec.md and openspec/changes/{change}/specs/<id>/spec.md):
{dependencies}

Approved specs, the graph, design.md and the code of other modules are READ-ONLY. Never run
`openspec apply`, `openspec archive` or `bare approve`.
"""

TESTER = """\
ROLE: tester. You may write only tests/{module}/**.

1. Write the spec tests of {module} in tests/{module}/: every scenario of the effective spec needs at least
   one test marked `@pytest.mark.spec("<Requirement>", "<Scenario>")` with the exact names, and every marker
   must name a scenario of the spec. Shared fixtures are in tests/conftest.py.
2. Derive the tests from the spec and the dependency contracts, not from existing code. Cover edge cases,
   failures, invariants, authorization/ownership, CSRF and rate limits where the spec defines them; give each
   scenario several cases (parametrize) so that code written for a single example fails.
3. Test through the public contract (exports, entrypoints, HTTP routes), not private internals.
{existing}4. The spec tests must reach 100% branch coverage of app/{module}/ once the code is correct.
5. Check the tests are valid (`uv run ruff check tests/{module}`) and run them
   (`uv run pytest tests/{module} -q`): where the code does not exist yet, they should fail.
{feedback}
Finally write {result} as JSON:
{{"status": "done", "summary": "<what the tests cover>", "tests": ["tests/...::test_name", ...]}}
"""

EXISTING_TESTS = """\
   The module has tests already: update the tests of changed scenarios, add the new ones and remove the
   tests of scenarios that no longer exist; leave the others as they are.
"""

CODER = """\
ROLE: coder. You may write only app/{module}/**. The tests in tests/{module}/ are READ-ONLY for you.

1. Implement {module} so that it meets its effective spec and the module node: {contract}.
2. Import other modules only as their declared public exports (`from app.<id> import <export>` or
   `from app.capabilities import <name>`), only declared public symbols, never bootstrap code
   (app.main, app.config, ...).{database}
3. Follow the module structure of AGENTS.md: {structure}
4. Loop on `uv run bare check {module} --change {change}` until it passes (architecture and traceability,
   ruff, pyright strict, the spec tests with 100% branch coverage, all module tests, vulture, Bandit, Semgrep).
5. Never weaken, skip or edit the tests. If a test contradicts the spec, report status "test_defect" with
   the test and the reason. If the spec or a contract is infeasible, incomplete or must change, report
   status "needs_design" with the reason: contracts change only in design with a new approval.
{feedback}
Finally write {result} as JSON:
{{"status": "done" | "test_defect" | "needs_design", "summary": "<what you did>",
 "reason": "<for test_defect or needs_design>"}}
"""

DATABASE_RULES = """
   You own the whole schema: models in app/capabilities/database/, exported from its __init__.py, and one
   hand-written migration per change in app/capabilities/database/migrations/versions/ named
   <UTC YYYYMMDDHHMMSS>_<snake_case>.py (`uv run alembic revision -m <snake_case>`); never edit applied
   revisions. Test upgrades from an empty database (fixture `empty_database`) and data preservation."""

AUDITOR = """\
ROLE: independent auditor. You are READ-ONLY: do not change any file except {result}.

1. Run `uv run bare check {module} --change {change}` and `uv run pytest tests/{module} -q`; include their results.
2. For every requirement and scenario of the effective spec, report met, not_met or no_evidence with
   file:line references to the code and the test that prove it.
3. Report observable behavior the spec does not describe and that checks cannot catch: unspecified routes
   or branches, data reachable across owners, state changes without CSRF or access checks, secrets in logs,
   mail or session, network calls, imports beyond the declared contracts, ORM models outside
   capabilities/database, background jobs registered as entrypoints, architecture or security violations.
4. Verdict: "rejected" if anything is not_met, has no_evidence or is an unresolved finding; else "accepted".

Write {result} as JSON:
{{"verdict": "accepted" | "rejected",
  "requirements": [{{"requirement": "...", "scenario": "...", "status": "met" | "not_met" | "no_evidence",
                    "evidence": ["app/...py:12", "tests/...py:30"]}}],
  "findings": [{{"severity": "high" | "medium" | "low", "location": "file:line", "message": "..."}}],
  "summary": "..."}}
"""


def render_spec(spec: Spec | None) -> str:
    if spec is None or not spec.requirements:
        return "(no requirements)"
    parts: list[str] = []
    for requirement in spec.requirements:
        parts.append(f"### Requirement: {requirement.name}\n{requirement.text}\n")
        for scenario in requirement.scenarios:
            parts.append(f"#### Scenario: {scenario.name}\n{scenario.text}\n")
    return "\n".join(parts)


def _dependencies(graph: Architecture, module: Module) -> str:
    if not module.dependencies:
        return "(none)"
    modules = graph.modules
    return "\n".join(
        f"- {dependency.module_id}: {modules[dependency.module_id].description} "
        f"Imports: {', '.join(dependency.imports)}"
        for dependency in module.dependencies
    )


def _common(change: str, graph: Architecture, module: Module, spec: Spec | None) -> str:
    return COMMON.format(
        module=module.id,
        type=module.type,
        change=change,
        node=json.dumps(module.to_json(), indent=2),
        spec=render_spec(spec),
        dependencies=_dependencies(graph, module),
    )


def _feedback(feedback: str | None) -> str:
    return f"\nFEEDBACK FROM THE PREVIOUS ATTEMPT (fix this):\n{feedback}\n" if feedback else ""


def tester(
    change: str, graph: Architecture, module: Module, spec: Spec | None, *, has_tests: bool, feedback: str | None = None
) -> str:
    return (
        _common(change, graph, module, spec)
        + "\n"
        + TESTER.format(
            module=module.id,
            existing=EXISTING_TESTS if has_tests else "",
            feedback=_feedback(feedback),
            result=RESULT_FILE,
        )
    )


def coder(change: str, graph: Architecture, module: Module, spec: Spec | None, *, feedback: str | None = None) -> str:
    if module.type == "capability":
        contract = f"export exactly {', '.join(module.exports)} from app/{module.id}/__init__.py"
        structure = (
            f"app/{module.id}/__init__.py exposes the whole public API and lists exactly the exports in a literal "
            "__all__; the internal layout is free."
        )
    else:
        symbols = ", ".join(f"{entrypoint.symbol} ({entrypoint.type})" for entrypoint in module.entrypoints)
        contract = f"define the entrypoints {symbols} (bare registers them)"
        directories = sorted({entrypoint.directory for entrypoint in module.entrypoints})
        structure = (
            f"use directories, no flat files next to __init__.py in app/{module.id}/ (routes/, scheduled_jobs/, "
            "background_jobs/, services/, schemas/, views/, dependencies/; create only what is needed). "
            + "; ".join(
                f"app/{module.id}/{directory}/__init__.py defines each {_SYMBOL_KINDS[directory]} "
                f"({', '.join(module.entrypoint_symbols(directory))}) "
                "and lists exactly those in a literal __all__"
                for directory in directories
            )
            + "."
        )
    return (
        _common(change, graph, module, spec)
        + "\n"
        + CODER.format(
            module=module.id,
            change=change,
            contract=contract,
            structure=structure,
            database=DATABASE_RULES if module.id == "capabilities/database" else "",
            feedback=_feedback(feedback),
            result=RESULT_FILE,
        )
    )


def auditor(change: str, graph: Architecture, module: Module, spec: Spec | None) -> str:
    return (
        _common(change, graph, module, spec)
        + "\n"
        + AUDITOR.format(module=module.id, change=change, result=RESULT_FILE)
    )
