# bare-py

`bare-py` is a development CLI for building modular FastAPI applications from specifications. Coding agents design and implement changes. Python enforces architecture, execution order, and verification. The generated code is editable and runs independently of `bare-py`.

## Two phases

1. **Design.** Define public contracts and acceptance scenarios in OpenSpec and save the target dependency graph in `app/dependencies.draft.json`. Pydantic validates its structure, and `graphlib.TopologicalSorter` checks for cycles and orders the modules. Features depend on capabilities, which expose a public API through `__all__`.
2. **Implement.** An explicit `bare implement <change-id>` records human approval of the design and file snapshot. The scheduler runs affected capabilities in parallel within each topological level and checks that level before advancing. Affected features run in parallel after the capabilities are ready. For example, `database` and `mailer` run together at level 0, then `accounts` uses both at level 1, then the `signup` and `profile` features run together.

Each coder gets a fresh Docker Sandbox with write access limited to its module and tests. Dependencies and shared files are read-only. Bare checks import boundaries and runs spec-linked pytest tests in Docker with isolated PostgreSQL databases. A separate read-only auditor reviews the code and assertions against approved scenarios. Bare generates the feature registry, verifies the whole project, then archives the OpenSpec change and promotes the draft graph.

## Python from routes to views

FastAPI routes render HTML using composable [htpy views written in Python](sample_app/app/features/home/views/home.py). You can import and test the views with pytest. HTMX handles browser interactivity without application-authored JavaScript. The template uses Tailwind for styling and async SQLAlchemy, PostgreSQL, and Alembic for persistence.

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
- The sandbox still exposes unrelated modules read-only. Restricting module visibility to the assigned module and its dependency tree is planned.
- Implementation supports Codex, Claude Code, and GitHub Copilot. Native schema-constrained graph generation (`bare design --generate`) supports Codex and Claude Code.

Run `uv run pytest` for the CLI and scheduler suite with fake agent runners. Use `uv run scripts/sample_app.py test` with local PostgreSQL for application tests and `uv run scripts/zap.py` for the Docker-based OWASP ZAP baseline.
