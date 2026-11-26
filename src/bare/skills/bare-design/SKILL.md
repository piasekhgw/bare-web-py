---
name: bare-design
description: Design a bare-py application change, including its complete dependency graph, public contracts and OpenSpec artifacts, for human approval before implementation.
---

# Design

Run `bare design --json` to get the current graph and project context. Read the application's `AGENTS.md`, existing OpenSpec specs, relevant code and user requirements. Follow the application architecture rules. Do not edit application code or tests during design.

If the user explicitly requests a CLI designer model or the context reports a configured `designer_model`, use `bare design <change-id> --draft <brief-file> --json` for a new change. Include the user's requirements and relevant code context in the brief. Pass an explicit model override with `--designer-model`. The selected designer prepares the graph and Markdown in the same call. Do not scaffold the change yourself before calling `--draft`. For an existing change, revise its artifacts in this session and disclose that the chat model is used.

## Design in this session

1. Start with the graph path reported by `bare design --json` (normally `app/dependencies.json`). Prepare a complete target graph with all retained and added modules and direct capability dependencies. Omit removed modules. Keep the capability graph acyclic and keep one draft per branch. Maximize feature independence, keep feature-specific logic local, and use small, cohesive capability contracts. Use `bare design --schema` for the graph format.
2. Scaffold new changes with `openspec new change <change-id>`. Write native OpenSpec proposal, design, tasks and delta specs. Define each module's responsibilities, public exports, feature entrypoints and acceptance scenarios. Keep dependency declarations in the graph. For a change with no spec delta, add `skip_specs: true` to the generated `.openspec.yaml`. Document any new third-party dependencies in `design.md` and have the developer update the application dependency configuration before approval.
3. Reconcile the graph with the contracts. Submit the full graph through `bare design <change-id> --dependencies <file> --json` or use `--dependencies -` for stdin. Bare validates the graph and OpenSpec artifacts together. Correct validation errors and repeat.

Present the validated graph diff, contract changes, requirements and execution levels. Ask the developer to review the draft graph and OpenSpec artifacts and start implementation with `bare implement <change-id>` in their terminal or explicitly invoke the `bare-implement` skill for the change. Stop before implementation. Do not approve on behalf of the developer. If the design changes, obtain new approval before implementation.
