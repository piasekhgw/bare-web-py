# AGENTS.md - `bare-rb` Gem (CLI & MCP Server)

## 1. What This Repository Is
`bare-rb` is a **development-only gem** (CLI now, MCP server later) that **sets up a Host application and installs/configures isolated modules** in it. It is **NOT an application**: nothing in this repository is served, except the reference app in `sample_app/`.
- **Delivery Model ("shadcn for Ruby backends"):** the gem copies plain, editable Ruby files into the user's repository so AI agents see 100% of the code. Generated apps list it as `gem "bare-rb", group: :development, require: false`; it is never loaded at runtime and never updates user files on its own.
- **Generated App Architecture:** "Host & Modules" modular monolith (Falcon, Roda, Sequel + PostgreSQL, Rodauth, Phlex, Tailwind, HTMX). The rules for code *inside* generated apps live in [lib/bare/templates/app/AGENTS.md](lib/bare/templates/app/AGENTS.md), which is copied into every app. Follow it when editing templates or `sample_app/`.
- **Gem Philosophy:** explicit over implicit; zero runtime dependencies (Ruby stdlib only: `optparse`, `fileutils`; an MCP SDK is the only planned exception); no ERB/templating engine — templates are real, runnable files copied verbatim, with a short, explicit list of substitutions in `Bare::AppGenerator#render`.

## 2. Directory Structure
```text
/
├── AGENTS.md                  # This file: gem rules & roadmap
├── bare-rb.gemspec            # Packages lib/ (incl. template dotfiles) and exe/
├── Gemfile                    # gemspec + minitest, rake
├── Rakefile                   # test, sample_app:generate, sample_app:test
├── exe/bare                   # CLI entry point -> Bare::CLI
├── lib/
│   ├── bare.rb
│   └── bare/
│       ├── version.rb
│       ├── cli.rb             # `bare new|version|help` (OptionParser)
│       ├── app_generator.rb   # Copies templates/app; substitutes AppConfig::NAME (app_config.rb) and the Gemfile bare-rb line
│       └── templates/
│           ├── app/           # Source of truth for `bare new` (Roda "Large Applications" layout: app.rb, routes/, views/, migrate/, ...)
│           └── modules/       # (planned) one directory per installable module
├── test/                      # Gem tests: generator, CLI, sample_app drift check (no database needed)
└── sample_app/                # Committed output of `bare new sample_app --bare-path ..`; runnable reference app
```

## 3. Development Workflow & Rules
1. **Templates are the source of truth.** Change `lib/bare/templates/app/`, then run `bundle exec rake sample_app:generate` to regenerate `sample_app/` (keeps its `Gemfile.lock`, `.bundle/` and built CSS; delete removed files by hand). If you prototype in `sample_app/`, port the change back to the template: `test/sample_app_test.rb` fails while they differ.
2. **Two test suites:** `bundle exec rake test` (gem; fast, no DB) and `bundle exec rake sample_app:test` (generated app; Minitest + rack-test against PostgreSQL `sample_app_test`). Run both after changing templates.
3. **Guarded substitutions:** every line rewritten by a generator is matched explicitly; if a template stops matching, generation raises instead of silently producing a broken app.
4. **Never clobber user code:** generators refuse non-empty destinations; future `bare add` must refuse to overwrite existing files and must print every file it creates or edits.
5. **No new runtime dependencies** in `bare-rb.gemspec` without discussing it first.

## 4. MVP Implementation Roadmap

### Phase 1: Host Template & Base UI (`lib/bare/templates/app`)
- [x] Setup `Gemfile` (`falcon`, `roda`, `sequel`, `pg`, `rodauth`, `phlex`, `tailwindcss-ruby`), `Rakefile` (`db:create`, `db:migrate`, `db:new_migration`, `test`, `tailwind:*`, `server`), `config.ru` (with `RubyVM::YJIT.enable`), `app_config.rb` (`AppConfig::NAME`), `db.rb` (PostgreSQL with `fiber_concurrency` extension) and `models.rb`, in the Roda "Large Applications" directory layout.
- [x] Create `Views::Layout` in Phlex (HTML5 boilerplate, HTMX CDN + SSE extension pinned with SRI, Tailwind CSS link, `<main hx-boost="true">`).
- [x] Create base Phlex wireframe components `Views::UI::{Button, Input, Card, Badge, Modal}` (Modal uses native `<dialog>`).
- [x] Create the Host `App < Roda` with `hash_branches` (`routes/*.rb`), helpers (`helpers/*.rb`) and `env['app.context']` initialization.

### Phase 2: Gem Skeleton & `bare new`
- [x] `bare-rb.gemspec` (no runtime dependencies), `exe/bare`, `Bare::CLI` (`new`, `version`, `help`), `Bare::AppGenerator`.
- [x] `sample_app/` generated with `--bare-path ..` and committed; drift test; `rake sample_app:generate` and `rake sample_app:test`.

### Phase 3: Module Installer (`bare add <module>`)
- [ ] Module templates in `lib/bare/templates/modules/<name>/` (files for `modules/<name>/`, migrations, and a small manifest with the mount path and required Host glue).
- [ ] `bare add <module>`: copy files into `modules/<name>/`, copy migrations into `migrate/` under fresh UTC timestamps, create `routes/<prefix>.rb` (`App.hash_branch`) and `test/web/<prefix>_test.rb` (must render every module view, so a removed or changed `Views::UI::*` component fails the app's tests); only ever create new files (refuse to overwrite), so no existing Host file is edited.
- [ ] `rake sample_app:generate` installs every module so `sample_app/` showcases all of them; the drift check must handle module migrations (deterministic timestamps).

Each module phase ships a module template in `lib/bare/templates/modules/<name>/`, installed with `bare add <name>` and showcased in `sample_app/`.

### Phase 4: Module 1 - `Modules::Auth` (Rodauth + Phlex)
- [ ] Create Sequel migration `migrate/<timestamp>_create_auth_tables.rb` for `accounts` and `account_password_hashes`.
- [ ] Create `Modules::Auth::App < Roda` configuring `:rodauth` plugin (`:login`, `:logout`, `:create_account`, `:reset_password`).
- [ ] Override default Rodauth views using Phlex classes (`Modules::Auth::Views::Login`, `Register`, `ResetPassword`).
- [ ] Mount `Modules::Auth::App` via `routes/auth.rb` at `/auth` and populate `env['app.context'][:user_id]`.

### Phase 5: Module 2 - `Modules::Billing` (Subscriptions)
- [ ] Create Sequel migration `migrate/<timestamp>_create_billing_customers.rb`.
- [ ] Create `Modules::Billing::App < Roda` with routes:
  - `GET /` (Pricing wireframe table & current subscription status in Phlex).
  - `POST /checkout` (Mock/Stripe checkout action via HTMX).
  - `POST /webhooks` (Webhook receiver updating `billing_customers`).
- [ ] Mount via `routes/billing.rb` at `/billing`.

### Phase 6: Module 3 - `Modules::AIChat` (Streaming Chat)
- [ ] Create Sequel migration `migrate/<timestamp>_create_ai_chat_tables.rb` for `ai_chat_threads` and `ai_chat_messages`.
- [ ] Create `Modules::AIChat::App < Roda` with routes:
  - `GET /` (Wireframe chat interface in Phlex showing message history).
  - `POST /messages` (Saves the user message and triggers the response).
  - `GET /stream/:message_id` (Uses Roda `:streaming` plugin on Falcon fibers to stream AI response chunks via Server-Sent Events `text/event-stream` into the Phlex/HTMX chat bubble).
- [ ] Mount via `routes/chat.rb` at `/chat`.

### Phase 7: Module 4 - `Modules::PWA`
- [ ] Create `Modules::PWA::App < Roda` serving dynamic `/manifest.json`, static `/service-worker.js`, and a Phlex `/offline` view.

### Phase 8: MCP Server (`bare mcp`)
- [ ] `bare mcp` starts a stdio MCP server inside the user's app (`bundle exec bare mcp`) exposing the same operations as the CLI as tools (list modules, add module, new migration), so AI agents set up and configure modules without hand-editing glue code.
- [ ] Publish the gem; generated apps then use the released `bare-rb` instead of `--bare-path`.

