---
name: bare-design
description: Design a bare-py application change, including its complete dependency graph, public contracts and OpenSpec artifacts, for human approval before implementation.
---

# Design

Run `bare design --schema` to get the architecture JSON Schema and `bare design --json` to get the current architecture and project context. Read the application's `AGENTS.md`, existing OpenSpec specs, relevant code and user requirements. Follow the application architecture rules. Do not edit application code or tests during design.

## Design the graph

Design the complete target graph with all retained and added modules. Omit removed modules. Each node represents one feature or capability. Each dependency names a capability and lists the public symbols the client module needs. Describe class methods and ORM fields in OpenSpec. The CLI derives module dependencies from these declarations, so a cycle between modules is invalid even when the individual calls are acyclic.

Optimize these objectives together, subject to correctness and the application architecture rules:

- Maximize feature independence and keep feature-specific logic local.
- Minimize the number of capabilities and inter-module dependencies.
- Minimize the number of exports and the number of imported symbols per dependency.
- Keep responsibilities cohesive and avoid oversized capabilities, premature sharing and unnecessary abstractions.

## Prepare the change

1. Prepare native OpenSpec artifacts, including delta specs at the matching module paths and technical rationale in `design.md`. Define public contracts and acceptance scenarios according to the application rules.
2. Generate the complete target as JSON conforming to the CLI schema. Submit it with `bare design <change-id> --architecture <file> --json`. Use `--architecture -` to read JSON from stdin. The CLI validates the change, writes `openspec/changes/<change-id>/architecture.json`, and returns the execution plan.
3. Correct validation errors and resubmit. Once validation succeeds, present the graph diff, contract changes, requirements and computed execution levels to the developer.
4. Ask the developer to commit the change and run `bare approve <change-id>` in an interactive terminal.

Stop before implementation. Do not approve on behalf of the developer. If the design changes, obtain new approval before implementation.
