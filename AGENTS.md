# AGENTS.md - `bare-py` Package (CLI)

## 1. What This Directory Is
`bare-py` is a **development-only CLI** that **sets up a project with a Host and installs isolated modules** in it. There is no `remove`/`configure` command: AI agents run the CLI from a terminal, and after installation all code is edited like any other code.
- **Delivery Model:** the package copies plain, editable Python files into the user's repository so AI agents see 100% of the code. Generated projects list it in the `dev` dependency group; it is never imported at runtime and never updates user files on its own.
- **Generated Project Architecture:** "Host & Modules" modular monolith in FastAPI conventions (one `app/` package: Host files `main.py`, `config.py` (pydantic-settings), `database.py`, `dependencies.py`, `access.py`, `middleware.py`; one package per installed module `app/<name>/` with `router.py`, `service.py`, `schemas.py`, `models.py`, `views.py`; Alembic in `alembic/`; tests in `tests/<name>/`; `fastapi dev`/`fastapi run`) built on uv, FastAPI, Uvicorn, SQLAlchemy 2 async + psycopg 3 + PostgreSQL, Alembic, Pydantic v2, htpy and HTMX). The rules for code *inside* generated projects live in [src/bare/templates/project/AGENTS.md](src/bare/templates/project/AGENTS.md), which is copied into every project.
- **Package Philosophy:** explicit over implicit; zero runtime dependencies; no templating engine. Modules depend only on the Host, never on each other; everything that happens between modules is explicit, simple code in the Host (a module that needs another one declares a hook with a safe default, the Host connects it), and the Host stays thin: no domain logic. Templates are real, runnable files copied verbatim, with guarded substitutions in `ProjectGenerator.generate` and `ModuleInstaller.install`.

## 2. Directory Structure
```text
bare-py/
├── AGENTS.md                  # This file: package rules & roadmap
├── pyproject.toml             # uv_build; script `bare`; dev group: pytest
├── src/bare/
│   ├── cli.py                 # `bare new|add|list|version|help` (standard library only)
│   ├── project_generator.py   # Copies templates/project; guarded substitutions
│   ├── module_installer.py    # Copies templates/modules/<name>; timestamps and chains migrations; refuses any conflict
│   └── templates/
│       ├── project/           # Source of truth for `bare new`
│       └── modules/           # Installable module templates
├── scripts/
│   ├── sample_app.py          # `uv run scripts/sample_app.py generate|test`
│   └── sample_app_builder.py  # Builds sample_app (also used by the drift test)
├── tests/                     # Package tests: generator, installer, CLI, module specifications, sample_app drift check
│   └── fixtures/modules/      # Fake modules for installer tests
└── sample_app/                # Committed output of `bare new sample_app --bare-path ..`; runnable reference app
```

## 3. Development Workflow & Rules
1. **Templates are the source of truth.** Change `src/bare/templates/`, then run `uv run scripts/sample_app.py generate` to regenerate `sample_app/` (keeps its `uv.lock`, `.venv/` and built CSS; delete removed files by hand). If you prototype in `sample_app/`, port the change back to the template: `tests/test_sample_app.py` fails while they differ.
2. **Two test suites:** `uv run pytest` (package; fast, no database) and `uv run scripts/sample_app.py test` (generated project; pytest + httpx against PostgreSQL `sample_app_test`). Run both after changing templates.
3. **Guarded substitutions:** every line rewritten by a generator is matched explicitly; if a template stops matching, generation raises instead of silently producing a broken app. `bare add` requires `--owner` exactly when the module's template contains `owner_table_placeholder`, and every template migration contains `revision = "revision_placeholder"` and `down_revision = "down_revision_placeholder"` exactly once (`tests/test_app_templates.py`).
4. **Migrations:** Alembic, in `alembic/versions/<UTC timestamp>_<description>.py`. The installer names each new migration with a timestamp (+1s each, never earlier than the latest existing file + 1s), uses the timestamp as its revision and chains it after the app's current head; several heads abort the install (`alembic merge heads` first).
5. **Never clobber user code:** `bare new` refuses non-empty destinations; `bare add` only creates new files (any conflict, including the same migration under another timestamp, aborts before writing) and prints every file it creates.
6. **Module specifications:** every module template has `__init__.py`, `router.py`, `service.py`, `schemas.py`, a `SPEC.md` and a short `AGENTS.md`. `SPEC.md` is the module's specification (contract with the Host, public API, tables, invariants, security, acceptance criteria with ids `AC-<n>`) naming every public function as `` `<module>.service.<function>` ``; keep it in sync with the code. `AGENTS.md` holds only working rules for the module and points to `SPEC.md`. The specification is not written in a README. Until the migration in Status is done, the specification still lives in each module's `AGENTS.md`.
7. **No runtime dependencies** in `pyproject.toml` without discussing it first.
8. **Spec-driven modules:** a developer works on the specification, not on the code; they read code only when they want to or when something fails. The pipeline is the target for new modules and changes of existing ones. Whatever a tool can check is checked by a tool; a model audits only what is left.
   1. **Draft:** one agent writes `SPEC.md` from the fixed section layout (rule 6). Every acceptance criterion has an id (`AC-1`, `AC-2`, ...). The security section states who may access which resource (ownership), CSRF, rate limits and what is public; scanners do not find logic flaws such as access to another user's data, so these rules need tests.
   2. **Approval:** the developer reads and approves only `SPEC.md`; this is the only manual gate.
   3. **Spec tests first:** a tester agent with fresh context sees only `SPEC.md` and writes the pytest tests, one per criterion, each marked `@pytest.mark.spec("AC-<n>")`. Each criterion gets several cases including edge cases, not one example value, so that code written to pass a single test fails. A test checks that every `AC-<n>` has a test and every marked test points to an existing `AC-<n>`.
   4. **Implementation:** a coder agent with fresh context gets `SPEC.md` and the tests; the tests are read-only for it. If a test looks wrong or the specification is infeasible or incomplete, the agent stops and reports; the contract changes only by going back to step 1 with a new approval.
   5. **Automatic loop (no model involved):** the module must pass `pyright --strict` (scope and noise to be checked on `sample_app` first), `ruff` and 100% of the spec tests. Branch coverage (`--cov-branch`) is measured by the spec tests only. The public surface is compared with `SPEC.md` (paths and methods, tables and columns, schema fields, public functions, environment variables, dependencies); `vulture` checks dead code. Optionally mutation tests (`mutmut`) prove that the tests catch faults. Cheap security tools run too: Bandit, Semgrep (`p/fastapi`) and a dependency audit (`uv audit` or `pip-audit`).
   6. **Audit:** an agent with fresh context (preferably another model) compares the working code with `SPEC.md` and only reports; it does not change code or specification. It reports per specification point (met, not met or no evidence, with file and line) and behaviour in the code that the specification does not describe and the step 5 checks did not catch. The module is rejected when anything is missing or anything undescribed is present. The developer decides whether to fix the code or the specification. The audit does not replace running `uv run pytest` and `uv run scripts/sample_app.py test`.
   7. **Heavy security gate:** OWASP ZAP (DAST, usually in Docker) needs a running app with a database and a session, so it is not part of every agent iteration. Its configuration lives in the Host template (`src/bare/templates/project/`), so every generated project can run it; bare-py runs it against `sample_app` when templates change (CI or nightly). The app serves htpy/HTMX HTML rather than a JSON API, so there is no OpenAPI fuzzing; logic flaws (ownership, CSRF) are covered by the spec tests.
   - **Changing a module** starts with a diff of `SPEC.md`, approved again, then steps 3-7. In generated projects the code is edited freely, so `SPEC.md` can drift from it; the audit is planned to be runnable again as a separate command.

## 4. Status
- [x] Host template (FastAPI app with `check_access`, sessions, CSRF, security headers, pydantic-settings, Alembic, htpy layout and `app.ui` components, tests).
- [x] `bare new`, `bare add`, `bare list`; sample_app and drift test.
- [ ] Move module specifications from `AGENTS.md` to `SPEC.md` (rule 6): `tests/test_module_templates.py`, rule 9 and structure notes in `src/bare/templates/project/AGENTS.md`, `sample_app/` (regenerate).
- [ ] Spec-driven toolchain (rule 8): `AC-<n>` ids and the `spec` pytest marker with the criterion/test match check; public-surface checks; ruff and pyright configuration; branch coverage and `vulture`; Bandit, Semgrep and dependency audit; OWASP ZAP configuration and a run against `sample_app`; rerunnable audit command.
- [ ] Generalize `--owner` to named references (`bare add ai_chat --owner accounts --ref document=docs_documents`): `SPEC.md` declares each reference and `ondelete`; installer substitutes `<name>_table_placeholder` and verifies the target table exists in migrations; tests check it.
- [ ] `ai_chat`, `pwa`.
- [ ] Publish the package; generated projects then use the released `bare-py` instead of `--bare-path`.
