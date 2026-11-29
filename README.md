# bare-py

`bare-py` is a development CLI for building modular FastAPI applications with coding agents. A change has two phases, **design** and **implement**. The design produces a dependency graph that Python uses to parallelize implementation and check the resulting code. The application ships as ordinary Python source and runs independently of the CLI.

## How a generated application fits together

| Module | Responsibility | Example from the sample app |
| --- | --- | --- |
| **Feature** | Owns an independently triggered behavior. It exposes one or more entrypoints and can depend on capabilities. | `features/home` owns `GET /` and the view that renders the home page. |
| **Capability** | Exposes a reusable Python API to features or other capabilities. Its package declares public symbols in `__all__`. | `capabilities/ui` exports layout and form components. `capabilities/database` owns the SQLAlchemy models and Alembic migrations. |

An **entrypoint** is how work starts. A feature exports FastAPI routers from `routes/` for HTTP requests, webhooks, or WebSocket connections. It can also export scheduled jobs from `scheduled_jobs/`. A background job queued by a handler stays internal to its owning module. Bare generates the central registry from the features, so adding a route leaves registration to the CLI. [Sample registry](sample_app/app/entrypoints.py)

Follow one request through the sample. FastAPI dispatches `GET /` to the `home` router. Its handler calls `home_page()`, a Python function that composes htpy elements with `ui.layout` and `ui.card`. That import explains the edge `home → ui` in the graph. Views can be composed, type-checked, and tested alongside handlers. HTMX provides browser interactions without handwritten JavaScript, and Tailwind supplies the CSS. [Route](sample_app/app/features/home/routes/pages.py) · [View](sample_app/app/features/home/views/home.py) · [Graph](sample_app/app/dependencies.json)

## From specification to verified code

1. **Design.** The designer writes public contracts and acceptance scenarios in OpenSpec and proposes a complete target graph. Pydantic validates the graph, and Python’s `graphlib.TopologicalSorter` detects cycles and orders dependencies. Cross-module imports are limited to public exports of directly declared capabilities. This keeps features independent and makes the boundaries checkable in code.
2. **Implement.** The developer approves the specs, graph, and file snapshot by invoking `bare implement <change-id>`. The scheduler runs affected capabilities in parallel within each level. Each level must pass its checks before the next starts. Affected features then run in parallel, and unchanged transitive dependents are rechecked.

For example, a change touching two independent capabilities, `database` and `mail`, can build both at level 0. An `accounts` capability using both follows at level 1. Features such as `signup` and `profile` can then be implemented concurrently. The repo includes a smaller runnable test fixture in which a new `greeting` capability precedes the `about` feature. [Example change](tests/fixtures/add-about)

Each coder gets a fresh Docker Sandbox with write access to its module and tests. Both coder and auditor receive only the assigned module and its direct and transitive capability dependencies from the module tree, alongside shared bootstrap, fixtures, and approved inputs. For example, a task for `home` sees `ui`; the sandbox omits `database`, `mail`, and `security`. Dependencies are read-only. Integration checks run separately on the complete candidate. After import checks and spec-linked pytest tests pass, a separate read-only auditor reviews the code and assertions against the approved scenarios. Verification runs in Docker with isolated PostgreSQL databases. Bare publishes the files and promotes the draft graph after whole-project checks and OpenSpec archival succeed.

## Try it locally

Run the [sample app](sample_app) with `uv` and Python 3.15+, then open `http://127.0.0.1:8000/`. Tailwind downloads its standalone binary on first use.

```sh
cd sample_app
mkdir -p static
uv run tailwindcss -i app/capabilities/ui/app.css -o static/app.css
uv run fastapi dev
```

For the full workflow, start at the repository root with Git, Node.js, and Docker. This example uses Codex on the host for design and Docker Sandboxes (`sbx`) for implementation. See [AGENTS.md](AGENTS.md#implementation-workflow) for runner setup.

```sh
npm install -g @fission-ai/openspec@2.1.1
demo_dir=$(mktemp -d)
uv run bare init "$demo_dir/bare-demo" --tools codex --bare-path "$PWD"
cd "$demo_dir/bare-demo"
uv lock
printf '%s\n' 'Add a public /about page with the application name.' |
  uv run bare design add-about --draft -
```

Review the plan and OpenSpec artifacts, then run `uv run bare implement add-about` to approve and start. Follow progress with `uv run bare status add-about --watch` in a second terminal in the project.

## Current scope

- PyPI publication is pending. Run the CLI from this checkout with Python 3.12+ and generated apps with Python 3.15+.
- Projects keep one draft graph per branch. Contract changes go back through design and require renewed approval.
- Implementation supports Codex, Claude Code, and GitHub Copilot. Native schema-constrained graph generation (`bare design --generate`) supports Codex and Claude Code.

Run `uv run pytest` for the CLI and scheduler suite with fake agent runners. Use `uv run scripts/sample_app.py test` with local PostgreSQL for application tests and `uv run scripts/zap.py` for the Docker-based OWASP ZAP baseline.
