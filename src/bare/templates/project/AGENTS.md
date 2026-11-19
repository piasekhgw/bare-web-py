# AGENTS.md - Application Architecture & AI Coding Rules

## 1. Project Overview & Philosophy
This application was scaffolded by **`bare-py`** (`bare new`), a modular, AI-first web application ecosystem in Python, laid out by FastAPI's conventions ("bigger applications": one package per domain, `APIRouter`, `Depends`, `pydantic-settings`, Alembic).
- **Core Philosophy:** explicit over implicit, no framework magic, 100% Python (backend + views), no-build frontend (no custom JS), strict module isolation.
- **Architecture Pattern:** "Host & Modules" (modular monolith). One `FastAPI()` app in `app/main.py` (the Host) includes the `APIRouter` of every module `app/<module>/`. Modules DO NOT know about each other; they share only the Host's code (`app/config.py`, `app/database.py`, `app/dependencies.py`, `app/mail.py`, `app/ui/`).
- **You Own the Code:** all files, including installed modules, are plain, editable Python files in this repository, so AI agents see 100% of the code. The `bare-py` package is only a **development-group CLI** (`uv run bare ...`) that scaffolded the Host and installed modules into `app/`. It is never imported at runtime, and it never updates files behind your back.

## 2. Tech Stack (Strict Constraints)
- **Language & tooling:** Python 3.15+, `uv` (dependencies in `pyproject.toml`, `uv.lock`; `uv add <package>`, `uv run <command>`). No `pip install`, no `requirements.txt`.
- **Web framework:** `FastAPI` (`fastapi dev` / `fastapi run` from `fastapi-cli`, on Uvicorn; async for thousands of concurrent SSE streams in AI workloads).
- **Validation & settings:** `Pydantic` v2 models for form/JSON input (`schemas.py`) and for every value a module's service returns; `pydantic-settings` for environment variables (`config.py`).
- **Database & ORM:** `PostgreSQL` (development and production) + `SQLAlchemy` 2.x async (`psycopg` 3 driver) in `app/database.py`; migrations with `Alembic` in `alembic/versions/`, named `<UTC YYYYMMDDHHMMSS>_<slug>.py`.
- **Sessions:** Starlette `SessionMiddleware`: a **signed, not encrypted** JSON cookie shared by every module. Never store a secret in it.
- **CSRF:** `app/dependencies.py` (one token per session, hidden `_csrf` field or `X-CSRF-Token` header, `Depends(require_csrf)` on every form `POST`).
- **E-mail:** standard library (`email`, `smtplib`) in `app/mail.py`: printed in development, collected in `mail.outbox` in tests, SMTP in production.
- **Views / components:** `htpy` (HTML written as Python expressions). **No Jinja, no `.html` templates.**
- **Styling:** `TailwindCSS` v4 (standalone CLI via `pytailwindcss`, lo-fi black & white wireframe look).
- **Interactivity:** `HTMX` (CDN pinned to exact versions with Subresource Integrity hashes, including `htmx-ext-sse` for AI streaming) + native HTML5 (`<dialog>`, Popover API, View Transitions API). **No Node.js, no package.json, no custom JS files** (except a static `service-worker.js` for a PWA).

## 3. Directory Structure
```text
/
├── AGENTS.md                  # AI agent instructions & specification (this file)
├── pyproject.toml             # Dependencies (bare-py in the dev group), pytest settings
├── alembic.ini                # Alembic settings (file names <UTC timestamp>_<slug>.py)
├── alembic/
│   ├── env.py                 # Alembic environment (sync psycopg, same DATABASE_URL)
│   └── versions/              # Migrations of the Host & modules (20261113120000_create_x.py)
├── app/
│   ├── main.py                # The Host: FastAPI app, middleware, 404 page, /static; includes every app/*/router.py
│   ├── config.py              # NAME, BaseAppSettings, Settings, get_settings()
│   ├── database.py            # Async engine, Session, get_session/SessionDep; no models
│   ├── dependencies.py        # current owner, csrf_token, require_csrf
│   ├── access.py              # check_access(request): Host-wide rules run before every route
│   ├── middleware.py          # Security headers, request log
│   ├── mail.py                # message(), deliver() per APP_ENV
│   ├── ui/                    # Shared UI: layout(), not_found_page(), components
│   ├── home/                  # The Host's home page (router.py, views.py)
│   └── <module>/              # ISOLATED MODULES (installed as plain Python files by the bare-py CLI)
├── static/app.css             # Compiled Tailwind CSS (git-ignored)
└── tests/                     # pytest + httpx against <project>_test (APP_ENV=test)
    ├── conftest.py            # test database, connection (rolled-back transaction), outbox, client, log_in fixtures
    ├── test_isolation.py      # Enforces module isolation rules
    ├── test_*.py              # Host tests (main, config, database, middleware, ui)
    └── <module>/              # One directory per module (test_<module>.py)
```
A module is a package `app/<name>/` with a `router.py`:
- `router.py`: `router = APIRouter(prefix="/<name>")` with the routes. **Private.**
- `service.py`: the public API (functions returning frozen Pydantic models or plain values).
- `schemas.py`: Pydantic models (service results, form/JSON input). Public.
- `models.py`: SQLAlchemy models. **Private.**
- `views.py`: htpy pages. **Private.**
- Optional: `config.py`, `dependencies.py`, `exceptions.py`, `utils.py`, constants or data files.
- `SPEC.md`: module specification and acceptance criteria; `AGENTS.md`: short working rules pointing to `SPEC.md`.

`uv run bare list` shows installable modules and marks the installed ones.
- `uv run bare add <module> [--owner TABLE] [--ref name=TABLE]` creates `app/<name>/`, a timestamped migration chained after the current Alembic head and `tests/<name>/`. `app/main.py` includes its router automatically. A module whose rows belong to an owner requires `--owner`; named foreign-key references use `--ref`.

To remove a module, delete its files by hand (`git` shows what `bare` created), remove the Host glue that references it (`app/access.py`, `app/dependencies.py`, `app/home/`), and add a new migration that drops its tables. Never delete or edit migrations that already ran.

## 4. Architecture & Isolation Rules (CRITICAL FOR AI AGENTS)
1. **Zero Cross-Module Imports:** code inside `app/<module>/` MUST NEVER import another `app/<module>/`. `tests/test_isolation.py` fails otherwise.
2. **Database Isolation & Named References:** each module only queries its own PostgreSQL tables. Rows that belong to someone carry `owner_id` with a foreign key to the table chosen at install time (`bare add <module> --owner accounts`). Additional named foreign keys use `--ref name=TABLE`; the migration contains a matching `<name>_table_placeholder` and the installer substitutes the table name.
   - The owner a request acts for comes from a dependency in the module's `dependencies.py` (`get_owner_id`), by default the Host's current owner dependency; change it there (e.g. to an organization) without touching the routes.
   - Module tests run `SET CONSTRAINTS ALL DEFERRED` inside their rolled-back transaction, so they need no owner or reference rows.
   - Deleting a referenced owner or row follows `ON DELETE RESTRICT` or `ON DELETE CASCADE`, declared in `SPEC.md` and enforced by migration code.
3. **Public API in `service.py`:** a module exposes its public API only as functions in `app/<name>/service.py` and models in `schemas.py`. They return plain values only: frozen Pydantic models (`ConfigDict(frozen=True)`), tuples/lists of them, `str`, `int`, `bool` or `None`, NEVER SQLAlchemy records, sessions or queries.
4. **Host Glue Only:** only the Host (`app/main.py`, `app/access.py`, `app/dependencies.py`, `app/home/`) may talk to two modules at once and pass a result from one to another. Modules receive what the Host decides through dependencies (`Depends(...)`), never by reading each other's state.
   - **Explicit control flow:** everything that happens between modules is written in the Host, as plain code you can read in one place. When a module needs a capability from another one, it declares a hook with a safe default in its `service.py`, and the Host connects it; the module works without the connection.
   - **Thin Host:** the Host connects modules with a few simple rules. Domain logic belongs to a module's `service.py`, not to the Host. Hooks take and return plain values (ids, `int`, `bool`, frozen models).
   - **Session:** the Host owns the session (`SessionMiddleware` in `app/main.py`). The current owner is exposed through `app/dependencies.py`; modules build their own dependencies on it, never on another module's session key.
   - **Access rules:** `check_access(request)` in `app/access.py` runs before every route (a global dependency of the app; not before `/static` or 404 pages).
   - **Security headers:** `SecurityHeadersMiddleware` adds `SECURITY_HEADERS` to every response.
   - **Request log:** `RequestLogMiddleware` writes one line per request to stdout (all environments but test; Uvicorn's access log is off): no client address, no bodies, and query values masked when the parameter name contains a word of `FILTERED_PARAM_PATTERN` (`key`, `token`, `code`, `password`, ...).
5. **Shared UI Only:** modules CAN use `from app import ui` (`ui.layout`, `ui.button`, `ui.input_field`, ...) to keep a unified wireframe look. Every module's tests render each of its views, so `uv run pytest` fails if a component, argument or variant it uses is removed or renamed.
6. **100% htpy Views:** every view is a function returning an htpy element (`h.div(class_="...")[children]`; `@with_children` for components that wrap content). No Jinja or `.html` files. Use HTMX attributes directly as keyword arguments. Render with `HTMLResponse(str(view))`.
7. **Minimal Structure:** a module starts with `router.py`, `service.py`, `schemas.py`, `models.py` and `views.py`. Add `config.py`, `dependencies.py`, `exceptions.py`, `utils.py`, constants or data files only when there is something to put in them.
8. **Private Internals:** `models.py`, `router.py` and `views.py` of a module are imported only inside `app/<name>/` and its tests `tests/<name>/`; the Host includes the router automatically.
9. **Module Specification:** every module has `app/<name>/SPEC.md` and a short `app/<name>/AGENTS.md`. Read them before changing the module or writing Host glue. `SPEC.md` is the contract: fixed layout, public paths and functions, tables and named references, invariants, security and acceptance criteria (`AC-<n>`). `AGENTS.md` holds only working rules and points to `SPEC.md`; a change to the contract updates it in the same commit.

## 5. UI/UX Guidelines (Raw Tailwind Wireframe)
- Use a strict **lo-fi / brutalist wireframe** palette: `bg-white`, `text-black`, `border-black` or `border-zinc-300`, `bg-zinc-100` for hover states.
- Keep Tailwind classes minimal and structural (`flex`, `grid`, `gap-4`, `p-4`, `border`).
- `layout()` enables `hx_boost` and View Transitions (`hx_swap="innerHTML transition:true"`) on `<main>`. Forms whose errors answer 4xx, or that redirect to another site, set `hx_boost="false"`.
