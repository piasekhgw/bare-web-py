---
name: bare-design
description: Design a bare-py application change, including its complete dependency graph, public contracts and OpenSpec artifacts, for human approval before implementation.
---

# Design

Read the application's `AGENTS.md`, existing OpenSpec specs, committed `openspec/architecture.json`, relevant code and user requirements. Follow the application architecture rules. Do not edit application code or tests during design.

## Design the graph

Design the complete target DAG, including unchanged, added, modified and removed modules as appropriate (removed modules are absent from the target). Each node declares its responsibility, type, direct dependencies and contract: entrypoints for features, public exports for capabilities.

Optimize these objectives jointly, subject to correctness and the hard architecture rules:

- Maximize feature independence; minimize dependencies on capabilities and keep feature-specific logic local.
- Minimize the number of capabilities and inter-module dependencies. Reuse existing capabilities when their responsibilities remain coherent.
- Preserve cohesion and narrow public contracts. Avoid catch-all capabilities, unnecessary abstractions and premature code sharing.

Do not impose fixed architectural layers or invent dependencies to share code unnecessarily. The LLM chooses boundaries, contracts and dependencies; the CLI validates the graph and computes levels and execution order.

## Prepare the change

1. Propose the smallest coherent change that satisfies the requirements and graph objectives.
2. Prepare native OpenSpec change artifacts, including delta specs at the matching module paths and technical rationale in `design.md`. Define public contracts and acceptance scenarios according to the application rules; update the complete target `openspec/changes/<change-id>/architecture.json`.
3. Run `bare design <change-id> --json` to validate the change and obtain the computed execution plan. Resolve errors in the design, not by bypassing checks.
4. Present the graph diff, public contract changes, requirements and computed execution levels to the developer. Request human approval of the entire change set through the CLI's approval mechanism: the developer commits the change and runs `bare approve <change-id>` in an interactive terminal.

Stop before implementation. Do not approve on behalf of the developer. If the design changes, obtain new approval before implementation.
