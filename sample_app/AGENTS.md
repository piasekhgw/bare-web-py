# AGENTS.md — Application

## Architecture

Use uv, FastAPI, Uvicorn, Pydantic v2, pydantic-settings, htpy and HTMX; when needed, SQLAlchemy 2 async, psycopg 3, PostgreSQL, Alembic and Procrastinate. Use library APIs directly; avoid unnecessary wrappers. `bare-web-py` is development-only; never import it at runtime.

Exactly two module types form a DAG. An edge `A -> B` means A depends on B.

- **Feature:** independently triggered functionality with at least one entrypoint: `route` (HTTP, including webhooks, or WebSocket) or `scheduled_job` (initiated by a schedule). Multiple entrypoints are allowed. Features may depend on capabilities or none, never other features.
- **Capability:** coherent public contract used by features or other capabilities. Capabilities may depend only on other capabilities. Exports may be functions, classes, types, ORM models or components. No mandatory `api.py`, service/repository layer or internal file layout.

Declare each direct dependency by capability name. A consumer may use any symbol listed in the dependency's package `__all__`. Transitive dependencies grant no import access. Document public symbols, including relevant class methods and ORM fields, in OpenSpec. Standard-library and third-party imports are allowed. No event bus, publish/subscribe, event consumers or hidden inter-module communication.

Background jobs are implementation details owned by the module performing the operation, not entrypoints. Task queues defer execution; they do not connect features. Specify schedules, retries, idempotency and concurrency where relevant.

`bare-web-py init` bootstraps the application. Features define their own entrypoints; `bare-web-py implement` registers them after module implementation. Bootstrap code contains no business logic and is outside the module dependency graph. Its HTTP error handler returns a generic 500 for unhandled database driver errors and logs the exception type without SQL, parameters or driver diagnostics. Code that catches database errors must also avoid logging sensitive values or the raw exception.

### Database

When persistence is needed, `database` owns the entire application schema, SQLAlchemy models, relationships, constraints, indexes and Alembic migrations. ORM models are its public API, with explicitly exported session access if required. Consumers write SQLAlchemy queries directly.

Only the `database` task may modify its models or migrations (`app/capabilities/database/migrations/`). Migrations are private artifacts, not graph nodes. Test upgrades on real PostgreSQL from an empty database and, where applicable, the previous schema; verify constraints and data preservation. Never rewrite applied revisions. Coordinate transaction/session ownership in the design.

Prefer Procrastinate for scheduled/background jobs when needed; coordinate its schema initialization/upgrades with `database`. No extra queue service by default.

## Layout and contracts

```text
app/
  main.py
  features/<name>/
  capabilities/<name>/
  capabilities/database/migrations/  # optional
  dependencies.json                 # implemented graph
  dependencies.draft.json           # complete target graph, while a change is open
tests/
  features/<name>/
  capabilities/<name>/
openspec/
  config.yaml
  specs/features/<name>/spec.md
  specs/capabilities/<name>/spec.md
  changes/<change-id>/
    specs/                          # delta specs, matching paths
```

Module IDs (`features/<name>`, `capabilities/<name>`) map directly to code and spec paths. Use native OpenSpec requirements, scenarios and delta specs; no local spec copies. The graph lists features and capabilities and their direct dependencies. Record those dependencies only in the graph. Use `bare-web-py design --schema` for the format and submit the complete target through `bare-web-py design <change-id> --dependencies <file>`. Keep one draft per branch with the OpenSpec artifacts for the same change. Approval covers both graphs, the approved specs and the current file snapshot, including uncommitted files. After checks and OpenSpec archival succeed, `bare-web-py implement` publishes the result and promotes the draft to `app/dependencies.json`. The draft stays in place if implementation fails.

OpenSpec defines module responsibilities, each public export and entrypoint, observable behavior, errors, invariants, security and acceptance scenarios. Public contracts specify signatures/types, pre/postconditions, side effects and concurrency/transaction semantics as applicable; database contracts include model fields and constraints. Preserve contracts in main OpenSpec specs after archival. Keep rationale in OpenSpec `design.md`; do not prescribe private details unnecessarily.

## Workflow

**Agents MUST NOT invoke `bare-web-py implement` without an explicit request from the developer to start or resume the named change.** The developer may run the command in a terminal or explicitly invoke the `bare-web-py-implement` skill for that change. Finishing a design, discussing the command or finding an earlier approval does not authorize a run. Coder and auditor tasks MUST NOT start another implementation run.

Use `bare-web-py-design` and `bare-web-py-implement`. In `design`, change specifications and graph, not application code or tests. In `implement`, follow the human-approved change; keep approved specs/contracts read-only. Missing or changed requirements/contracts require a return to `design` and renewed approval. Never bypass the scheduler or approval with generic OpenSpec apply. The coder owns both code and tests for its assigned module and preserves assertions for unchanged behavior. The read-only auditor reviews the code and test diff against the approved scenarios and existing contracts affected by the change.

## Quality

`bare-web-py check` verifies that modules and their tests import only public exports of declared direct dependencies and that the literal `__all__` declarations are valid. It also checks feature registration and package structure. Tests and independent audit verify that the implemented public API, entrypoints and behavior match OpenSpec.

Require ruff, `pyright --strict`, all spec-derived tests, 100% branch coverage from spec tests, vulture, Bandit, Semgrep (`p/fastapi`) and `uv audit`. Tests must trace requirements/scenarios and cover edge cases, failures, invariants, cross-module contracts and application bootstrap. Test authorization, ownership, CSRF and rate limits where relevant; scanners alone are insufficient. Mutation testing is not required. Independent audit covers behavior static checks cannot prove; unresolved findings block completion.

## Module structure

Every module is a Python package. Keep `__init__.py` files empty or limited to a short package docstring, explicit re-exports and a literal `__all__`. Define implementation and initialize state in descriptively named modules.

### Features

Use directories rather than flat files:

- `routes/`: HTTP, webhook and WebSocket routes.
- `scheduled_jobs/`: scheduled jobs.
- `background_jobs/`: deferred execution.
- `services/`: business logic.
- `schemas/`: Pydantic schemas.
- `views/`: htpy views and components.
- `dependencies/`: FastAPI dependencies.

Create only directories that are needed. Additional descriptive directories are allowed.

Every feature MUST define at least one entrypoint in `routes/` or `scheduled_jobs/`.

Re-export each `APIRouter` from `routes/__init__.py` and each job from `scheduled_jobs/__init__.py`, listing them in the respective literal `__all__`. bare-web-py generates the feature registry, and the application loads the listed routers and jobs. Specify routes, protocols and job schedules in OpenSpec.

Background jobs are not entrypoints.

### Capabilities

- Internal file and directory structure is unrestricted.
- Every capability MUST explicitly re-export its entire public API through its root `__init__.py` and `__all__`.
- Other modules may import only these exported symbols, directly from the capability package.
- The exported symbols MUST match the approved OpenSpec contract.
- Direct imports from another capability's internal files or subpackages are prohibited.
- No mandatory API, service or repository layer.

### Enforcement

`bare-web-py check` validates entrypoints, public exports, module dependencies and import boundaries.
