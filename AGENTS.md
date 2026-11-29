# AGENTS.md — `bare-py`

## Purpose

`bare-py` is a development-only CLI for spec-driven development of modular FastAPI applications. LLMs design and implement; deterministic code enforces architecture, approval, execution order and checks. There are exactly two development phases: `design` and `implement`.

- Generate plain, editable Python files. `bare-py` is a dev dependency, never imported at application runtime. Never overwrite unrelated user files or update projects automatically.
- Keep the CLI independent of coding-agent vendors; prefer the standard library and discuss new package dependencies first.
- `src/bare/template/AGENTS.md` defines generated-application architecture, contracts and quality rules. `src/bare/skills/bare-design/SKILL.md` defines graph design objectives and design instructions; `src/bare/skills/bare-implement/SKILL.md` defines how to invoke implementation. Keep these files consistent; do not duplicate their rules here.

## CLI and integration

- `bare init [--tools <tools>]`: bootstrap a project from `src/bare/template/`, initialize OpenSpec, install skills and record the selected coding agents in `[tool.bare].tools`. Optional `--model` and role-specific flags record project defaults.
- `bare tools add <tool>`: enable another coding-agent integration in an existing project and retain the configured runner and auditor.
- `bare design <change-id> --draft <brief-file>`: have one designer prepare the target graph and OpenSpec artifacts together for a new change. Validate both before publishing. Use `--designer-model <model>` to override the designer model.
- `bare design --schema`: output the JSON Schema generated from the strict Pydantic dependency graph models.
- `bare design [<change-id>]`: provide design context, validate OpenSpec artifacts and the target graph, and compute the execution plan from the current graph (`app/dependencies.json`) and draft (`app/dependencies.draft.json`). Use `--dependencies <file>` to submit target JSON for validation and CLI serialization.
- `bare design <change-id> --generate <brief-file>`: ask the configured designer for the complete target graph with the generated JSON Schema as a native output constraint, then validate and save it. Use `--designer codex` or `--designer claude` to select a designer enabled for the project and `--model <model>` to select its model for this run.
- `bare implement <change-id>`: record approval from the developer’s explicit invocation, then run the scheduler, verification and finalization. Reuse a valid approval when resuming. Stream role, check and module progress during execution. Use `--runner <tool>` to select a tool enabled for the project. Override models with `--model` or the role-specific flags `--coder-model` and `--auditor-model`.
- `bare status <change-id> [--watch]`: show the latest implementation by module, role and attempt across all runners. With `--watch`, follow events until Ctrl+C. Add `--json` to get a snapshot or a JSONL stream while watching. The latest run is recorded at `.bare/status/<change-id>.jsonl` and remains readable after finalization.
- `bare check [module]`: rerun deterministic checks independently.

Ship two vendor-neutral skills (`bare-design` and `bare-implement`) following the Agent Skills standard. Maintain their source in `src/bare/skills/`.

Support Claude Code, Codex and GitHub Copilot. Install skills into agent-specific directories and configure OpenSpec for the selected tools. Prompt for tool selection when omitted in interactive mode. Generate `CLAUDE.md` referencing `AGENTS.md` when needed.

Use stable exit codes and `--json` results for agents. Keep scheduling, validation and snapshot verification in Python.

Use native OpenSpec Markdown, delta specs, validation and archive. Pin a version supporting nested spec paths and integration-test validation and archival. No local spec copies, custom spec format or archiver. Do not let generic OpenSpec apply bypass approval or scheduling.

## Implementation workflow

Validate the complete target graph against the application rules. Derive the module DAG and topological levels from direct module dependencies with `graphlib`. Check actual cross-module imports and exports during implementation. Derive affected modules and execution levels from approved changes; reuse unchanged verified modules and recheck affected transitive dependents. No fixed architectural layers.

**Agents MUST NOT invoke `bare implement` without an explicit request from the developer to start or resume the named change.** An explicit invocation of the `bare-implement` skill for that change qualifies. Completing design, mentioning the command, or finding an approval record does not authorize a run. Coder and auditor tasks must never start the scheduler from inside a run.

Approval is the only manual gate, not a third phase. Hash the approved specs, design, target graph/contracts and file snapshot. Implementation accepts uncommitted project files. Material changes invalidate approval. Task progress metadata does not. For the MVP, an explicit developer invocation of `bare implement` is approval, whether it comes from a terminal or an explicit request through the `bare-implement` skill. Verify approval and baseline before implementation and protect approved inputs throughout.

1. Implement capabilities by topological level: level 0 has no dependencies; each other level is one above the highest dependency level. Run independent tasks in parallel; advance only after the level passes checks.
2. Implement affected features in parallel after the capability phase completes.
3. Centrally generate the feature registry (including removals), run whole-project checks, archive via OpenSpec and promote the draft graph in the verified output. Publish only after conflict checks. Do not report success if finalization fails.

Failed prerequisites block dependent tasks. Keep minimal progress data for safe retry/resume, not additional workflow phases. Contract or requirement changes return to `design` and require renewed approval.

For each module, run separate fresh-context coder and auditor tasks.

- The coder receives approved requirement deltas and relevant fixtures. The coder implements the module and writes its traceable tests, demonstrating expected failures before implementation where practicable. Preserve tests for unchanged behavior.
- After deterministic checks pass, an independent read-only auditor reviews the code and test diff against the supplied requirement deltas. Verify scenario evidence and test assertions. Report observable behavior outside the approved change. Request a recheck by requirement name and explain the potential impact when a repair touches previously accepted behavior. Findings cite the location and the expected and observed behavior. A behavioral regression also identifies the approved scenario and how to reproduce it.
- Return actionable findings and only the associated requirement deltas to the coder. Keep prior acceptances within the run. The next audit receives the pending deltas and the diff since the last reviewed candidate. The scheduler executes each reported regression test against the rejected code and checks the repaired candidate before audit. Route contract questions to design and shared problems to their owner. Retry interrupted or invalid reports on the same candidate. Unresolved findings block completion.

Use a small interchangeable agent-runner interface and fake runner for tests. The built-in Claude Code, Codex and GitHub Copilot runners use local Docker Sandboxes (`sbx`). Install `sbx` and run `sbx login`. On a fresh installation, initialize the network policy with `sbx policy init balanced`. Configure the selected tool on the host:

- Claude Code: run `sbx run claude` and use `/login`.
- Codex: run `sbx secret set openai --oauth`.
- Copilot: run `gh auth login`, then `sbx secret set github --command 'gh auth token'`.

Give each agent task a fresh sandbox and a projected workspace. Project module code and tests using the assigned module and its transitive closure of declared capability dependencies. Keep unrelated module trees outside the sandbox. Mount dependencies, shared bootstrap, shared fixtures, approved inputs, `pyproject.toml` and `uv.lock` read-only. Mount only the assigned code and test directories for a coder and the result directory for each role read-write. Keep the checkout and host authentication directories outside worker mounts. Verify write scopes centrally before accepting edits. Agents may install tools in their sandbox, and developers decide changes to project dependencies.

Run deterministic checks and their isolated databases in Docker, using an environment prepared from `uv.lock`. Custom runner commands also use Docker. Set `[tool.bare].docker_image` to use a prebuilt Docker image for checks and custom runners. Prepare or refresh `uv.lock` before starting implementation.

## Development

- `src/bare/template/` is the single project template and source of truth. Copy real runnable files with guarded substitutions; no templating engine or module templates. Skills live separately under `src/bare/skills/`.
- Regenerate `sample_app/` with `uv run scripts/sample_app.py generate`; keep the drift test and explicitly remove obsolete generated files.
- Run `uv run pytest` and `uv run scripts/sample_app.py test` after template changes (the latter uses PostgreSQL `sample_app_test`). Retain Docker OWASP ZAP baseline (`uv run scripts/zap.py`, fail on warnings) for template changes/CI, not each agent iteration.

## Refactoring roadmap

Reuse existing generator, sample app, checks and test-first/audit code. These are target tasks, not claims of current implementation.

- [x] Consolidate the project template; migrate sample app to features/capabilities, centralize database models/migrations, register entrypoints and remove legacy Host wiring and obsolete commands/dependencies.
- [x] Integrate OpenSpec nested specs, archival, graph manifests, validators, affected-module planning and change-level approval.
- [x] Implement two-phase CLI and two skills; prevent approval bypass.
- [x] Implement isolated coder and auditor tasks, agent runner, level scheduler and safe resume; test with fake runner.
- [x] Adapt traceability, architecture and quality checks; test graph violations, migration upgrades, jobs, bootstrap and approval invalidation.
- [ ] Regenerate sample app, update fixtures and drift tests, run both suites and ZAP; publish the package.
