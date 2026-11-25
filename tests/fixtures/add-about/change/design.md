## Context

The greeting is shared text, so it lives in a capability the about page depends on.

## Decisions

- `greeting(name)` returns plain text; the feature renders it with `ui.layout`.
