---
name: bare-web-py-implement
description: Execute a bare-web-py change explicitly requested by the developer and report results or required redesign.
---

# Implement

Read the application's `AGENTS.md` and identify the intended OpenSpec change. Invoke the CLI only when the developer explicitly asks to start or resume implementation of that change. A direct invocation of this skill for the change qualifies. Selecting the skill while discussing the workflow, quoting a command, completing a design or seeing a previous approval does not qualify. Run `bare-web-py implement <change-id>` with your terminal tool so the developer can see progress from the same invocation. Use `uv run bare-web-py implement <change-id>` if `bare-web-py` is installed in the project's uv environment. Pass an explicitly requested runner with `--runner` and a shared model ID or alias with `--model`. Forward role overrides using `--coder-model` or `--auditor-model`. The runner must be one of the tools enabled for the project. The CLI records approval from this invocation and captures the current files as a snapshot before running implementation.

The CLI schedules modules from the approved dependency graph. Each coder implements the supplied requirement deltas and writes its spec tests. After deterministic checks pass, a read-only auditor reviews the code and test diff against those deltas. Retries carry the relevant requirement deltas and findings. The audit retains accepted requirements within that run and rechecks them when it identifies an impact.

Keep the command's progress visible. Use a terminal session that can yield while the process is still running when available, and poll that same session until it exits. Relay significant changes in the conversation, including the active module and role, retries, and failures, using the CLI's output. For scripted use, `--json` sends progress to stderr and the final JSON result to stdout. Use `bare-web-py status <change-id> --json` to inspect the latest status later.

Do not implement modules directly, dispatch subagents yourself, bypass approval, use generic OpenSpec apply, or alter approved artifacts. The CLI owns dependency ordering, coder and auditor tasks, checks, entrypoint registration and archival.

- If implementation fails, report the failing module and diagnostics; resume only on an explicit developer request, preserving the approved contracts.
- If requirements or contracts must change, return to `bare-web-py-design` and obtain renewed approval before retrying.

Report completion only after the CLI confirms successful verification and finalization. bare-web-py runs the built-in agents in local Docker Sandboxes (`sbx`) and verifies their changes separately in Docker using `uv.lock`. It then publishes the verified files and promotes `app/dependencies.draft.json` to `app/dependencies.json`. Report blocked or failed work explicitly. `bare-web-py check [module]` can rerun deterministic checks independently.
