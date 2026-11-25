---
name: bare-implement
description: Execute an approved bare-py change using the deterministic CLI scheduler and report results or required redesign.
---

# Implement

Read the application's `AGENTS.md` and identify the intended OpenSpec change. Run `bare implement <change-id>`; use `--json` for structured results. The CLI verifies human approval and the baseline before running implementation.

The CLI schedules modules from the approved dependency graph and supplies each task with the effective OpenSpec for its module and its direct dependencies.

Do not implement modules directly, dispatch subagents yourself, bypass approval, use generic OpenSpec apply, or alter approved artifacts. The CLI owns dependency ordering, tester/coder/auditor tasks, checks, entrypoint registration and archival.

- If approval is missing or invalid, request human approval or return to design as appropriate.
- If implementation fails, report the failing module and diagnostics; use the CLI's retry/resume mechanism for code failures without changing approved contracts.
- If requirements or contracts must change, return to `bare-design` and obtain renewed approval before retrying.

Report completion only after the CLI confirms successful verification and finalization. The finalization commit promotes the approved `dependencies.draft.json` to `dependencies.json`. Report blocked or failed work explicitly. `bare check [module]` can rerun deterministic checks independently.
