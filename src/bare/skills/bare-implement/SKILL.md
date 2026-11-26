---
name: bare-implement
description: Execute an approved bare-py change using the deterministic CLI scheduler and report results or required redesign.
---

# Implement

Read the application's `AGENTS.md` and identify the intended OpenSpec change. Run `bare implement <change-id>` with your terminal tool so the developer can see progress from the same invocation. Use `uv run bare implement <change-id>` if `bare` is installed in the project's uv environment. Pass an explicitly requested runner with `--runner` and a shared model ID or alias with `--model`. Forward role overrides using `--tester-model`, `--coder-model` or `--auditor-model`. The runner must be one of the tools enabled for the project. The CLI verifies human approval and the baseline before running implementation.

The CLI schedules modules from the approved dependency graph and supplies each task with the effective OpenSpec for its module and its direct dependencies.

Keep the command's progress visible. Use a terminal session that can yield while the process is still running when available, and poll that same session until it exits. Relay significant changes in the conversation, including the active module and role, retries, and failures, using the CLI's output. For scripted use, `--json` sends progress to stderr and the final JSON result to stdout. Use `bare status <change-id> --json` to inspect the latest status later.

Do not implement modules directly, dispatch subagents yourself, bypass approval, use generic OpenSpec apply, or alter approved artifacts. The CLI owns dependency ordering, tester/coder/auditor tasks, checks, entrypoint registration and archival.

- If approval is missing or invalid, request human approval or return to design as appropriate.
- If implementation fails, report the failing module and diagnostics; use the CLI's retry/resume mechanism for code failures without changing approved contracts.
- If requirements or contracts must change, return to `bare-design` and obtain renewed approval before retrying.

Report completion only after the CLI confirms successful verification and finalization. The finalization commit promotes the approved `dependencies.draft.json` to `dependencies.json`. Report blocked or failed work explicitly. `bare check [module]` can rerun deterministic checks independently.
