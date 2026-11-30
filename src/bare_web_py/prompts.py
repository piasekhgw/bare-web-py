"""Prompts of the fresh-context coder and auditor tasks of `bare-web-py implement`.

Every agent writes its result as JSON to .bare/result.json in its workspace;
bare-web-py validates the workspace diff against the task's write scope itself, so
the prompts state the rules but are not the security boundary.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from bare_web_py.graph import Capability, Module
from bare_web_py.specs import Delta

RESULT_FILE = ".bare/result.json"
AUDIT_DIFF = ".bare-audit.diff"

PROJECT_RULES = """\
Follow AGENTS.md. Use the supplied requirement deltas and findings as the contract for this task.
Do not read other spec files. Report needs_design if a material decision is missing. Approved inputs are read-only.
Never run `openspec apply`, `openspec archive` or `bare-web-py implement`.
Use `uv run` with the project's `pyproject.toml` and `uv.lock`.
Only your module and its declared dependency tree are present. Shared fixtures may require omitted modules.
For focused tests that need no shared fixtures, use pytest --noconftest if fixture imports are unavailable.
The scheduler runs integration checks on the complete candidate.
Write the task result to `.bare/result.json`.
"""

CODER_PROFILE = """\
ROLE: coder.
Use literal `@pytest.mark.spec("<Requirement>", "<Scenario>")` markers from the approved spec.
Shared fixtures live in `tests/conftest.py`. Import only public exports of declared direct capability
dependencies. Preserve the assertions for unchanged behavior.
"""

AUDITOR_PROFILE = """\
ROLE: independent auditor.
Your only writable file is `.bare/result.json`. Use the scheduler's checks as evidence for the rules
they establish. Do not rerun `bare-web-py check` or the full module test suite. Run targeted checks when
needed to evaluate behavior or reproduce a finding.
"""

MODULE_HEADER = """\
You work on module `{module}` of change `{change}` in an isolated workspace.
"""

CODER_RETRY = """\
Write scope: app/{module}/** and tests/{module}/**.
Address the reported failures on the current candidate. Run focused checks for your changes.
For every finding of kind regression, add a distinct spec test and return its exact pytest node ID
(including any parameter suffix). The scheduler runs those tests on the rejected code, then checks
the new candidate. For a test_defect, correct the test's assertions. Preserve unaffected tests.
The scheduler runs the full check suite before audit.{database}

Write {result} as JSON:
{{"status": "done" | "needs_design", "summary": "<what changed>",
 "regressions": {{"<finding ID>": "<pytest node ID>"}}, "reason": "<for needs_design>"}}
"""

DATABASE_TESTS = """\
   Keep existing generic database tests. The scheduler applies the approved schema and upgrades it to
   the candidate on PostgreSQL. Add tests for application-specific data preservation, schema constraints
   and migration outcomes described in the spec.
"""

CODER = """\
Write scope: app/{module}/** and tests/{module}/**.

1. Add or update spec tests for changed scenarios, public contracts, edge cases and failures. Keep
   unchanged tests and ensure every supplied scenario has a test. Where practicable, demonstrate that
   new tests fail for the expected reason before implementing the change.
2. Implement the supplied change: {contract}. {structure}{database}
3. Run focused tests and checks. The scheduler runs the full check suite, including traceability and
   100% branch coverage of the module by spec tests, before the audit.
4. If the spec or a contract is infeasible, incomplete or must change, report "needs_design" with the reason.
Finally write {result} as JSON:
{{"status": "done" | "needs_design", "summary": "<what you did>", "reason": "<for needs_design>"}}
"""

DATABASE_RULES = """
   You own the whole schema: models in app/capabilities/database/, exported from its __init__.py, and one
   hand-written migration per change in app/capabilities/database/migrations/versions/ named
   <UTC YYYYMMDDHHMMSS>_<snake_case>.py (`uv run alembic revision -m <snake_case>`); preserve approved
   revisions. Reuse the existing tests for installation on an empty database and verify any
   application-specific data preservation tests. The scheduler checks the upgrade from the approved schema.
   If overlength writes must fail, include an overlength value whose excess characters are spaces.
   PostgreSQL can truncate those characters in varchar(n). Use text with a length CHECK when the
   contract requires rejection. For timestamps that must remain unchanged on update, test an
   explicit write to the protected field through PostgreSQL."""

AUDITOR = """\
The scheduler ran these checks on this candidate:
{checks}

1. Review the latest code and test diff in `{diff}` against the supplied deltas. After a valid audit
   the next diff starts at that candidate. Report met, not_met or no_evidence for every listed scenario,
   even when rejecting. Review all supplied delta operations and verify the test assertions.
2. Check the latest diff for observable behavior outside the approved change. During a recheck, use
   the separately marked previously reviewed changes to evaluate their impact on the named requirements.
   Report any violation you find against the affected approved requirement. Keep prior acceptances
   for behavior outside the requested rechecks.
3. If the diff could affect a previously accepted requirement listed by name, request its recheck
   with an object containing "requirement" (the exact name), "location" (file and line), and
   "reason" (the possible impact). Use each supplied name at most once. If none need a recheck,
   return "recheck": [].
   Report concrete problems outside the approved change as findings using the kinds below.
4. Reject for unresolved findings; accept when the affected behavior is supported by the evidence.
   Every blocker must have a unique ID and one kind:
   - "regression": an in-scope violation with an exact approved requirement and scenario, reproduction steps,
     expected and observed behavior. Give the coder enough evidence to reproduce it.
   - "test_defect": inadequate or incorrect test for an exact approved scenario. Identify the assertion
     or missing case and describe the expected behavior and the evidence currently provided in expected
     and observed.
   - "out_of_spec": observable behavior added outside the approved contract. Include reproduction,
     expected and observed behavior; omit requirement and scenario if there is no approved pair.
   - "needs_design": the approved contract leaves the expected behavior undecided. Ask the precise question.
   - "out_of_scope": the fix belongs in shared infrastructure or another module. Name the path and owner.
   Record the latter two kinds with the ID, kind, location and message fields.
Write {result} as JSON:
{{"verdict": "accepted" | "rejected",
  "requirements": [{{"requirement": "...", "scenario": "...", "status": "met" | "not_met" | "no_evidence",
                    "evidence": ["app/...py:12", "tests/...py:30"]}}],
  "findings": [{{"id": "F1", "kind": "regression", "severity": "high", "location": "file:line",
                "message": "...", "requirement": "...", "scenario": "...", "reproduction": "...",
                "expected": "...", "observed": "..."}}],
  "recheck": [],
  "summary": "..."}}
"""


def requirement_deltas(deltas: Sequence[Delta], module: str) -> dict[str, str]:
    by_name: dict[str, str] = {}
    for delta in deltas:
        if delta.spec != module:
            continue
        if delta.rename:
            old, name = delta.rename
            body = f"- FROM: ### Requirement: {old}\n- TO: ### Requirement: {name}"
        elif requirement := delta.requirement:
            name = requirement.name
            lines = [f"### Requirement: {name}\n{requirement.text}"]
            lines.extend(f"#### Scenario: {item.name}\n{item.text}" for item in requirement.scenarios)
            body = "\n\n".join(lines)
        else:
            continue
        text = f"## {delta.operation} Requirements\n{body}"
        by_name[name] = f"{by_name[name]}\n\n{text}" if name in by_name else text
    return by_name


def _shared_fixtures(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except (FileNotFoundError, SyntaxError):
        return []

    names: set[str] = set()
    for statement in tree.body:
        if not isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for decorator in statement.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if ast.unparse(target) not in {"pytest.fixture", "pytest_asyncio.fixture", "fixture"}:
                continue
            name = statement.name
            if isinstance(decorator, ast.Call):
                for keyword in decorator.keywords:
                    value = keyword.value
                    if keyword.arg == "name" and isinstance(value, ast.Constant) and isinstance(value.value, str):
                        name = value.value
                        break
            names.add(name)
    return sorted(names)


@dataclass(frozen=True)
class ProjectProfiles:
    coder: str
    auditor: str

    @classmethod
    def from_baseline(cls, root: Path) -> ProjectProfiles:
        fixtures = _shared_fixtures(root / "tests" / "conftest.py")
        fixture_index = f"Shared fixture names: {', '.join(fixtures)}.\n" if fixtures else ""
        return cls(
            coder=CODER_PROFILE + fixture_index + PROJECT_RULES + "\n",
            auditor=AUDITOR_PROFILE + PROJECT_RULES + "\n",
        )


@dataclass(frozen=True)
class ModuleContext:
    change: str
    module: Module
    deltas: Mapping[str, str]
    profiles: ProjectProfiles

    @cached_property
    def header(self) -> str:
        return MODULE_HEADER.format(change=self.change, module=self.module.id)

    def requirements(self, names: set[str]) -> str:
        text = "\n\n".join(delta for name, delta in self.deltas.items() if name in names)
        return f"\nApproved requirement delta:\n{text or '(none for this task)'}\n"


def _feedback(feedback: str | None) -> str:
    return f"\nFeedback from the previous attempt:\n{feedback}\n" if feedback else ""


def _test_index(tests: Mapping[tuple[str, str], Sequence[str]], scenarios: set[tuple[str, str]]) -> str:
    lines = [
        f"- {requirement} / {scenario}: {', '.join(tests[requirement, scenario])}"
        for requirement, scenario in sorted(scenarios & tests.keys())
    ]
    return "\nTest marker index (verify assertions in the cited tests):\n" + ("\n".join(lines) or "(none)") + "\n"


def coder(
    context: ModuleContext,
    *,
    feedback: str | None = None,
    findings: Mapping[str, Mapping[str, str]],
    names: set[str],
    previous_failure: str | None = None,
) -> str:
    module = context.module
    database = DATABASE_RULES + "\n" + DATABASE_TESTS if module.id == "capabilities/database" else ""
    if feedback or findings:
        return (
            context.profiles.coder
            + context.header
            + "\n"
            + CODER_RETRY.format(module=module.id, result=RESULT_FILE, database=database)
            + context.requirements(names)
            + ("\nAudit findings:\n" + json.dumps(findings, indent=2) + "\n" if findings else "")
            + _feedback(feedback)
        )
    if isinstance(module, Capability):
        contract = "implement the public API affected by the approved delta"
        structure = f"re-export that API from {module.code_dir}/__init__.py and list it in a literal __all__."
    else:
        contract = "implement the entrypoints affected by the approved delta"
        structure = (
            "use directories, with no flat files next to the feature's __init__.py. "
            "Re-export the FastAPI routers and scheduled jobs through literal __all__ lists in "
            "routes/__init__.py and scheduled_jobs/__init__.py as applicable. bare-web-py registers those exports."
        )
    return (
        context.profiles.coder
        + context.header
        + f"\nTarget module node:\n{json.dumps(module.to_json(), indent=2)}\n"
        + context.requirements(names)
        + "\n"
        + CODER.format(
            module=module.id,
            contract=contract,
            structure=structure,
            database=database,
            result=RESULT_FILE,
        )
        + _feedback(previous_failure)
    )


def auditor(
    context: ModuleContext,
    *,
    passed_checks: Sequence[str],
    tests: Mapping[tuple[str, str], Sequence[str]],
    changed_files: Sequence[str],
    required_scenarios: set[tuple[str, str]],
    names: set[str],
    accepted: set[str],
    feedback: str | None = None,
    prior_findings: Mapping[str, Mapping[str, str]],
    impact: Sequence[Mapping[str, str]],
) -> str:
    return (
        context.profiles.auditor
        + context.header
        + context.requirements(names)
        + "\n"
        + AUDITOR.format(
            checks="\n".join(f"- {check}: passed" for check in passed_checks),
            diff=AUDIT_DIFF,
            result=RESULT_FILE,
        )
        + "\nFiles changed in the latest diff (code and tests):\n"
        + ("\n".join(f"- {path}" for path in changed_files) or "(none)")
        + "\n"
        + (
            "\nScenarios updated by the approved spec delta. An acceptance must provide evidence for each:\n"
            + "\n".join(f"- {requirement} / {scenario}" for requirement, scenario in sorted(required_scenarios))
            + "\n"
            if required_scenarios
            else ""
        )
        + _test_index(tests, required_scenarios)
        + "\nPreviously accepted requirement names: "
        + (", ".join(sorted(accepted)) or "(none)")
        + "\n"
        + ("\nReasons to recheck selected requirements:\n" + json.dumps(impact, indent=2) + "\n" if impact else "")
        + (
            "\nPreviously reported findings. Verify their resolution and behavior affected by the repair:\n"
            + json.dumps(prior_findings, indent=2)
            + "\n"
            if prior_findings
            else ""
        )
        + _feedback(feedback)
    )
