# bare-web-py

`bare-web-py` is a development CLI for building modular FastAPI applications with coding agents. A change has two phases, **design** and **implement**. The design produces a dependency graph that Python uses to parallelize implementation and check the resulting code. The application ships as ordinary Python source and runs independently of the CLI.

## How a generated application fits together

| Module | Responsibility | Example from the sample app |
| --- | --- | --- |
| **Feature** | Owns an independently triggered behavior. It exposes one or more entrypoints and can depend on capabilities. | `features/accounts` handles registration, sign-in and password reset. `features/posts` lets signed-in users manage their own posts. |
| **Capability** | Exposes a reusable Python API to features or other capabilities. Its package declares public symbols in `__all__`. | `capabilities/auth_session` resolves the signed-in account. `capabilities/database` owns the SQLAlchemy models and Alembic migrations. |

An **entrypoint** is how work starts. A feature exports FastAPI routers from `routes/` for HTTP requests, webhooks, or WebSocket connections. It can also export scheduled jobs from `scheduled_jobs/`. A background job queued by a handler stays internal to its owning module. bare-web-py generates the central registry from the features, so adding a route leaves registration to the CLI. [Sample registry](sample_app/app/entrypoints.py)

Follow `GET /posts` through the sample. FastAPI resolves the signed-in account through `auth_session`. The handler uses `database` to query posts owned by that account and renders the list as HTML with htpy. The views are ordinary Python functions. HTMX provides browser interactions without handwritten JavaScript, and Tailwind supplies the CSS. [Route](sample_app/app/features/posts/routes/pages.py) · [View](sample_app/app/features/posts/views/__init__.py) · [Graph](sample_app/app/dependencies.json)

## From specification to verified code

1. **Design.** The designer writes public contracts and acceptance scenarios in OpenSpec and proposes a complete target graph. Pydantic validates the graph, and Python’s `graphlib.TopologicalSorter` detects cycles and orders dependencies. Cross-module imports are limited to public exports of directly declared capabilities. This keeps features independent and makes the boundaries checkable in code.
2. **Implement.** The developer approves the specs, graph, and file snapshot by invoking `bare-web-py implement <change-id>`. The scheduler runs affected capabilities in parallel within each level. Each level must pass its checks before the next starts. Affected features then run in parallel, and unchanged transitive dependents are rechecked.

In the sample, `database`, `mail`, `security` and `ui` are independent capabilities at level 0. `auth_session` depends on `database`, so it sits at level 1. If a change affects both `accounts` and `posts`, they can run in parallel once the affected capabilities pass verification. The repository includes the archived change that introduced this workflow. [OpenSpec archive](sample_app/openspec/changes/archive/2026-11-29-add-password-auth-and-posts)

Each coder gets a fresh Docker Sandbox with write access to its module and tests. Both coder and auditor receive only the assigned module and its direct and transitive capability dependencies from the module tree, alongside shared bootstrap, fixtures, and approved inputs. For example, a task for `home` sees `ui`; the sandbox omits `database`, `mail`, and `security`. Dependencies are read-only. Integration checks run separately on the complete candidate. After import checks and spec-linked pytest tests pass, a separate read-only auditor reviews the code and assertions against the approved scenarios. Verification runs in Docker with isolated PostgreSQL databases. bare-web-py publishes the files and promotes the draft graph after whole-project checks and OpenSpec archival succeed.

## Run `sample_app` locally

The sample app includes account registration, sign-in and private posts. You need `uv`, Python 3.15+ and a PostgreSQL server listening on `localhost:5432`. The commands below use your OS username as the PostgreSQL role. That role needs permission to create the database. [Sample app](sample_app)

From the repository root, prepare the database and CSS once.

```sh
cd sample_app
uv sync --locked
createdb -h localhost sample_app_development
uv run --locked alembic upgrade head
mkdir -p static
uv run --locked tailwindcss -i app/capabilities/ui/app.css -o static/app.css
uv run --locked fastapi dev
```

Open <http://localhost:8000/>, select **Register**, and sign in to create your first post.

## Try the bare-web-py workflow

For the full workflow, start at the repository root with Git, Node.js, and Docker. This example uses Codex on the host for design and Docker Sandboxes (`sbx`) for implementation. See [AGENTS.md](AGENTS.md#implementation-workflow) for runner setup.

```sh
npm install -g @fission-ai/openspec@2.1.1
demo_dir=$(mktemp -d)
uv run bare-web-py init "$demo_dir/bare-demo" --tools codex --bare-web-py-path "$PWD"
cd "$demo_dir/bare-demo"
uv lock
printf '%s\n' 'Add a public /about page with the application name.' |
  uv run bare-web-py design add-about --draft -
```

Review the plan and OpenSpec artifacts, then run `uv run bare-web-py implement add-about` to approve and start. Follow progress with `uv run bare-web-py status add-about --watch` in a second terminal in the project.

## Current scope

- PyPI publication is pending. Run the CLI from this checkout with Python 3.12+ and generated apps with Python 3.15+.
- Projects keep one draft graph per branch. Contract changes go back through design and require renewed approval.
- Implementation supports Codex, Claude Code, and GitHub Copilot. Native schema-constrained graph generation (`bare-web-py design --generate`) supports Codex and Claude Code.

To use this release in an existing app, update its development dependency and any matching `[tool.uv.sources]` entry to `bare-web-py`, move its runner settings to `[tool.bare-web-py]`, refresh `uv.lock`, and use the renamed skills. Local run history stays in `.bare/`.

Run `uv run pytest` for the CLI suite and `uv run --directory sample_app --locked pytest` for the application suite. The application tests use local PostgreSQL and create `sample_app_test` if needed.
