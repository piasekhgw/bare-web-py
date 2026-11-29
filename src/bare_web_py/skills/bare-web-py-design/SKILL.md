---
name: bare-web-py-design
description: Design a bare-web-py application change, including its complete dependency graph, public contracts and OpenSpec artifacts, for human approval before implementation.
---

# Design

Run `bare-web-py design --json` to get the current graph and project context. Read the application's `AGENTS.md`, existing OpenSpec specs, relevant code and user requirements. Follow the application architecture rules. Do not edit application code or tests during design.

If the user explicitly requests a CLI designer model or the context reports a configured `designer_model`, use `bare-web-py design <change-id> --draft <brief-file> --json` for a new change. Include the user's requirements and relevant code context in the brief. Pass an explicit model override with `--designer-model`. The selected designer works out the graph and OpenSpec contracts together in the same call. Do not scaffold the change yourself before calling `--draft`. For an existing change, revise its artifacts in this session and disclose that the chat model is used.

## Design in this session

- Design the module boundaries, direct capability dependencies, public contracts, entrypoints and acceptance scenarios together. Use the graph path reported by `bare-web-py design --json` (normally `app/dependencies.json`) as the starting point. Revisit boundaries, edges and contracts as the scenarios expose gaps. Retain unaffected graph nodes and edges, omit removed modules, and keep the graph acyclic. Keep feature logic local and capability contracts small and cohesive.
- Use `bare-web-py design --schema` for the graph format and keep one draft per branch. Scaffold new changes with `openspec new change <change-id>`. Prepare the native OpenSpec proposal, design, tasks and delta specs. Specify responsibilities and public contracts in OpenSpec and record dependency lists in the graph. For a change with no spec delta, add `skip_specs: true` to the generated `.openspec.yaml`. Document any new third-party dependencies in `design.md` and have the developer update the application dependency configuration before approval.
- Check that each contract and scenario fits its module and that the graph includes the direct capabilities it needs. Submit the full graph through `bare-web-py design <change-id> --dependencies <file> --json` or use `--dependencies -` for stdin. bare-web-py validates the graph and OpenSpec artifacts together. Correct validation errors in the affected artifacts and repeat.

Present the validated graph diff, contract changes, requirements and execution levels. Ask the developer to review the draft graph and OpenSpec artifacts and start implementation with `bare-web-py implement <change-id>` in their terminal or explicitly invoke the `bare-web-py-implement` skill for the change. Stop before implementation. Do not approve on behalf of the developer. If the design changes, obtain new approval before implementation.
