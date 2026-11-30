# bare-web-py

![status: experimental](https://img.shields.io/badge/status-experimental-orange)

**A Python CLI for building FastAPI applications with coding agents.** Give it a feature brief and it produces a design you can review. Once you approve it, the CLI assigns work by module, runs tests on the combined application, and publishes the verified changes to your checkout. The result is ordinary Python source you can edit and deploy independently.

The engineering problem is coordination. Two agents can work on sign-in and private posts at the same time, but both need to agree on how a browser session identifies an account. In bare-web-py, that agreement lives in a specification and a dependency graph. Python uses the graph to decide **what can run in parallel, what each agent can see, and which imports are legal**.

> [!WARNING]
> **Experimental.** The CLI and development workflow may change between releases.

## A real change from brief to code

The [sample application](sample_app) has registration, password recovery and private posts. One change added a profile page where a signed-in user can see their own email. The same privacy requirement appears in the design, route and tests.

| Artifact | What to look for |
| --- | --- |
| [Change proposal](sample_app/openspec/changes/archive/2026-11-29-add-user-profile/proposal.md) | The requested behavior and the scope of the change. |
| [Acceptance scenarios](sample_app/openspec/specs/features/profile/spec.md) | Even if the URL names another account, the page must show the email belonging to the current session. |
| [Dependency graph](sample_app/app/dependencies.json) | The profile feature declares direct dependencies on session authentication, database access and shared UI. |
| [FastAPI route](sample_app/app/features/profile/routes/pages.py) | The account ID comes from a session dependency. The query selects one column, the email, for that account. |
| [Scenario tests](sample_app/tests/features/profile/test_profile.py) | A test signs in as one account and passes a second account’s ID in the URL. It checks the returned email and the columns read from PostgreSQL. |

## How the CLI coordinates the work

There are two phases. During **design**, a coding agent turns the brief into OpenSpec requirements, acceptance scenarios and a proposed module graph. The developer reviews these together. Invoking **implement** approves that version of the change and starts the scheduler.

### One graph drives scheduling and import checks

A **feature** owns an entrypoint such as an HTTP route. A **capability** exposes reusable Python code through its package’s `__all__`. Features can share a capability without importing one another.

The CLI compares the current and proposed graphs. Pydantic validates their structure, and Python’s `graphlib.TopologicalSorter` orders the work. In the sample, `auth_session` depends on `database`. If both change, the database must pass its checks first. Once the affected capabilities pass, features such as `accounts` and `posts` can run in parallel. The CLI also inspects Python imports with the standard library’s AST parser, so reaching into another capability’s private files fails verification. [Planner](src/bare_web_py/graph.py) · [Import checks](src/bare_web_py/architecture.py)

### Each agent gets a different view of the project

Each coder starts in a fresh Docker Sandbox with the assigned module, its reachable dependencies and shared bootstrap files. For example, a coder working on the home page can read the UI capability. The accounts and database module trees stay outside its workspace. The coder can edit its own module and tests. A separate auditor gets read-only application files, and the scheduler checks the proposed edits against the allowed paths before accepting them. [Workspace selection](src/bare_web_py/workspace.py) · [Sandbox mounts](src/bare_web_py/sandbox.py)

### A regression test has to fail on the rejected code

When the auditor reports a behavioral regression, the coder supplies a repair and a pytest test tied to the approved scenario. The scheduler takes that test back to the rejected implementation. If it passes there, the repair goes back to the coder because the test also accepts the bug.

```mermaid
flowchart LR
    A[Auditor reports regression] --> B[Coder submits fix and test]
    B --> C{Test fails on rejected code?}
    C -->|No| B
    C -->|Yes| D[Run checks on repaired code]
    D -->|Pass| E[Fresh audit]
```

The CLI’s own test suite exercises both outcomes using a fake agent runner. [Regression replay](src/bare_web_py/scheduler.py) · [Scheduler tests](tests/test_scheduler.py)

### Approval survives interruptions and detects conflicting edits

Approval records hashes of the specs, design, target graph and project snapshot, including uncommitted work. On resume, the scheduler can reuse compatible, previously audited modules. Before publishing, it regenerates the feature registry, runs whole-project checks, archives the change through OpenSpec and checks for conflicting edits in the checkout. Parallel verification tasks get separate PostgreSQL databases. [Approval records](src/bare_web_py/approval.py) · [Publication and recovery](src/bare_web_py/snapshot.py)

## Run the sample app

Start PostgreSQL on `localhost:5432`. With `uv` and Python 3.15+ available, run these commands from the repository root.

```sh
cd sample_app
uv sync --locked
createdb -h localhost sample_app_development  # first run only
uv run --locked alembic upgrade head
mkdir -p static
uv run --locked tailwindcss -i app/capabilities/ui/app.css -o static/app.css
uv run --locked fastapi dev
```

Open [localhost:8000](http://localhost:8000/), register an account and sign in. For subsequent starts, run `uv run --locked fastapi dev` from `sample_app`.

## Try the development workflow

The CLI runs from this checkout with Python 3.12+. PyPI publication is pending. The built-in runners support Codex, Claude Code and GitHub Copilot. To try a change in the sample app, install OpenSpec 2.1.1 and configure its selected runner, Codex. [Runner setup](AGENTS.md#implementation-workflow)

From `sample_app`, draft a change and inspect its execution plan.

```sh
npm install -g @fission-ai/openspec@2.1.1
printf '%s\n' 'Add a public /about page with the application name.' |
  uv run bare-web-py design add-about --draft -
uv run bare-web-py design add-about
```

After reviewing the design, run `uv run bare-web-py implement add-about` to approve it and start implementation. Follow individual modules and audit attempts in a second terminal with `uv run bare-web-py status add-about --watch`.

Run both test suites from the repository root.

```sh
uv run pytest                                 # CLI and scheduler
uv run --directory sample_app --locked pytest  # application, with local PostgreSQL
```
