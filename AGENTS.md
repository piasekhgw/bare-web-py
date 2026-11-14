# AGENTS.md - `bare-rb` Gem (CLI & MCP Server)

## 1. What This Repository Is
`bare-rb` is a **development-only gem** (CLI now, MCP server later) that **sets up a Host application and installs/configures isolated features** in it.
- **Delivery Model:** the gem copies plain, editable Ruby files into the user's repository so AI agents see 100% of the code. Generated apps list it as `gem "bare-rb", group: :development, require: false`; it is never loaded at runtime and never updates user files on its own.
- **Generated App Architecture:** "Host & Features" modular monolith (Falcon, Roda, Sequel + PostgreSQL, Rodauth, Phlex, Tailwind, HTMX). The rules for code *inside* generated apps live in [lib/bare/templates/app/AGENTS.md](lib/bare/templates/app/AGENTS.md), which is copied into every app.
- **Gem Philosophy:** explicit over implicit; zero runtime dependencies; no ERB/templating engine — templates are real, runnable files copied verbatim, with a short, explicit list of substitutions in `Bare::AppGenerator#render`.

## 2. Directory Structure
```text
/
├── AGENTS.md                  # This file: gem rules & roadmap
├── bare-rb.gemspec            # Packages lib/ (incl. template dotfiles) and exe/
├── Gemfile                    # gemspec + minitest, rake
├── Rakefile                   # test (sample_app:* tasks come from rakelib/)
├── rakelib/                   # sample_app.rake (sample_app:generate, sample_app:test) + SampleAppBuilder (also used by the drift check)
├── exe/bare                   # CLI entry point -> Bare::CLI
├── lib/
│   ├── bare.rb
│   └── bare/
│       ├── version.rb
│       ├── cli.rb             # `bare new|add|version|help` (OptionParser)
│       ├── app_generator.rb   # Copies templates/app; substitutes AppConfig::NAME (app_config.rb) and the Gemfile bare-rb line
│       ├── feature_installer.rb # Copies templates/features/<name> into an app; timestamps migrations; refuses any conflict
│       └── templates/
│           ├── app/           # Source of truth for `bare new` (Roda "Large Applications" layout: app.rb, routes/, views/, migrate/, ...)
│           └── features/      # One directory per installable feature, mirroring the app tree
├── test/                      # Gem tests: generator, installer, CLI, sample_app drift check (no database needed)
│   └── fixtures/features/     # Fake feature templates for installer tests
└── sample_app/                # Committed output of `bare new sample_app --bare-path ..` + every feature; runnable reference app
```

## 3. Development Workflow & Rules
1. **Templates are the source of truth.** Change `lib/bare/templates/`, then run `bundle exec rake sample_app:generate` to regenerate `sample_app/` (keeps its `Gemfile.lock`, `.bundle/` and built CSS; delete removed files by hand). If you prototype in `sample_app/`, port the change back to the template: `test/sample_app_test.rb` fails while they differ.
2. **Two test suites:** `bundle exec rake test` (gem; fast, no DB) and `bundle exec rake sample_app:test` (generated app; Minitest + rack-test against PostgreSQL `sample_app_test`). Run both after changing templates.
3. **Guarded substitutions:** every line rewritten by a generator is matched explicitly; if a template stops matching, generation raises instead of silently producing a broken app.
4. **Never clobber user code:** `bare new` refuses non-empty destinations; `bare add` only creates new files (any conflict aborts before writing) and prints every file it creates.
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

### Phase 3: Feature Installer (`bare add <feature>`)
- [x] Feature templates in `lib/bare/templates/features/<name>/` mirror the app tree, no manifest: `features/<name>/...`, `migrate/<description>.rb` (no timestamp), `routes/<prefix>.rb` (`App.hash_branch`) and `test/web/<prefix>_test.rb` (must render every feature view, so a removed or changed `Views::UI::*` component fails the app's tests). Files are copied verbatim.
- [x] `bare add <feature>` (`Bare::FeatureInstaller`): copies the template into the current app, prefixing migrations with UTC timestamps (+1s each); refuses if any target file, `features/<name>/` or the same migration (any timestamp) exists, writing nothing; never edits existing files (incl. Gemfile).
- [x] `rake sample_app:generate` installs every feature (`rakelib/sample_app_builder.rb`, fixed install times, so the drift check sees deterministic migration filenames).

Each feature phase ships a feature template in `lib/bare/templates/features/<name>/`, installed with `bare add <name>` and showcased in `sample_app/`.

### Phase 4: Feature 1 - `Features::Auth` (Rodauth + Phlex)
- [ ] Create Sequel migration `migrate/<timestamp>_create_auth_tables.rb` for `accounts` and `account_password_hashes`.
- [ ] Create `Features::Auth::App < Roda` configuring `:rodauth` plugin (`:login`, `:logout`, `:create_account`, `:reset_password`).
- [ ] Override default Rodauth views using Phlex classes (`Features::Auth::Views::Login`, `Register`, `ResetPassword`).
- [ ] Mount `Features::Auth::App` via `routes/auth.rb` at `/auth` and populate `env['app.context'][:user_id]`.

### Phase 5: Feature 2 - `Features::Billing` (Subscriptions)
- [ ] Create Sequel migration `migrate/<timestamp>_create_billing_customers.rb`.
- [ ] Create `Features::Billing::App < Roda` with routes:
  - `GET /` (Pricing wireframe table & current subscription status in Phlex).
  - `POST /checkout` (Mock/Stripe checkout action via HTMX).
  - `POST /webhooks` (Webhook receiver updating `billing_customers`).
- [ ] Mount via `routes/billing.rb` at `/billing`.

### Phase 6: Feature 3 - `Features::AIChat` (Streaming Chat)
- [ ] Create Sequel migration `migrate/<timestamp>_create_ai_chat_tables.rb` for `ai_chat_threads` and `ai_chat_messages`.
- [ ] Create `Features::AIChat::App < Roda` with routes:
  - `GET /` (Wireframe chat interface in Phlex showing message history).
  - `POST /messages` (Saves the user message and triggers the response).
  - `GET /stream/:message_id` (Uses Roda `:streaming` plugin on Falcon fibers to stream AI response chunks via Server-Sent Events `text/event-stream` into the Phlex/HTMX chat bubble).
- [ ] Mount via `routes/chat.rb` at `/chat`.

### Phase 7: Feature 4 - `Features::PWA`
- [ ] Create `Features::PWA::App < Roda` serving dynamic `/manifest.json`, static `/service-worker.js`, and a Phlex `/offline` view.

### Phase 8: MCP Server (`bare mcp`)
- [ ] `bare mcp` starts a stdio MCP server inside the user's app (`bundle exec bare mcp`) exposing the same operations as the CLI as tools (list features, add feature, new migration), so AI agents set up and configure features without hand-editing glue code.
- [ ] Publish the gem; generated apps then use the released `bare-rb` instead of `--bare-path`.

