# AGENTS.md - Application Architecture & AI Coding Rules

## 1. Project Overview & Philosophy
This application was scaffolded by **`bare-rb`** (`bare new`) — a modular, AI-first web application ecosystem in Ruby.
- **Core Philosophy:** Explicit over implicit, zero framework magic, 100% Ruby (Backend + Views), No-Build Frontend (Zero custom JS), Strict Feature Isolation.
- **Architecture Pattern:** "Host & Features" (Modular Monolith). Features are completely independent Roda applications that DO NOT know about each other. Only the Host (the root `App` in `app.rb`) mounts features and passes context between them.
- **You Own the Code:** All files, including `features/`, are plain, editable Ruby files in this repository, so AI agents have 100% context visibility. The `bare-rb` gem is only a **`:development` group CLI tool** (`require: false`) that scaffolded the Host and installs features into `/features/`. It is never loaded at runtime, and it never updates files behind your back.

## 2. Tech Stack (Strict Constraints)
- **Language:** Ruby 4.0+ (with `YJIT` enabled at boot for sub-millisecond Roda + Phlex execution)
- **Application Server:** `Falcon` (Fiber-based async Rack server supporting HTTP/2 and thousands of non-blocking concurrent SSE streams for AI workloads)
- **Web Routing / Framework:** `Roda` (Routing tree architecture, Server-Sent Events `:streaming` support)
- **Database & ORM:** `PostgreSQL` (both in dev and production) + `Sequel` ORM (`pg` gem, `Sequel.extension :fiber_concurrency` loaded before connecting for Falcon compatibility, standard Sequel migrations in `migrate/` named `<UTC YYYYMMDDHHMMSS>_<snake_case>.rb` and run by `Sequel::TimestampMigrator`).
- **Sessions:** Roda `:sessions` plugin in the Host (encrypted JSON cookie, string keys), shared with every mounted feature.
- **Authentication:** `Rodauth` (running inside an isolated Auth feature on PostgreSQL, `bcrypt` password hashes)
- **E-mail:** `mail` gem, configured in `mail.rb` (`:logger` in development, `:test` in tests, SMTP in production)
- **Views / Components:** `Phlex` (`phlex` gem - HTML written in 100% pure Ruby classes, **NO `.erb` files allowed**)
- **Styling:** `TailwindCSS` (via standalone CLI / `tailwindcss-ruby`, wireframe/lo-fi black & white aesthetic)
- **Interactivity & Animations:** `HTMX` (via CDN pinned to exact versions with Subresource Integrity hashes, including `htmx-ext-sse` for AI streaming) + Native HTML5 (`<dialog>`, Popover API, View Transitions API). **NO Node.js, NO package.json, NO custom JS files** (except a static `service-worker.js` for PWA).

## 3. Directory Structure
Follows the Roda ["Large Applications" conventions](https://github.com/jeremyevans/roda/blob/master/doc/conventions.rdoc#large-applications), plus `features/`.
```text
/
├── AGENTS.md                  # AI Agent instructions & specification (this file)
├── app.rb                     # The Host: `App < Roda` (plugins, hash_branches, root route; loads routes/ and helpers/)
├── app_config.rb              # AppConfig::NAME (DB names, titles), AppConfig.env and AppConfig.env_var (see Environment Variables)
├── mail.rb                    # Mail delivery method per RACK_ENV
├── config.ru                  # Rack entry point (enables RubyVM::YJIT and runs App on Falcon)
├── db.rb                      # Database connection only (fiber_concurrency extension), no models
├── models.rb                  # Requires db.rb and models/*.rb (`bundle exec irb -r ./models`)
├── Gemfile                    # Dependencies (falcon, roda, sequel, pg, rodauth, bcrypt, mail, phlex; bare-rb in :development)
├── Rakefile                   # db:create, db:migrate, db:new_migration[name], test (default), tailwind:build/watch, server
├── assets/
│   └── app.css                # Tailwind input (compiled to public/assets/app.css, git-ignored)
├── public/                    # Static files served by Roda :public plugin
├── helpers/                   # Instance methods of App used by routes (context.rb: context)
├── migrate/                   # Timestamped Sequel migrations for Host & Features (20261113120000_create_x.rb)
├── models/                    # Host-owned Sequel::Model classes, one file per model
├── routes/                    # One file per URL prefix: `App.hash_branch("auth")` mounts a feature
├── views/                     # Phlex views
│   ├── layout.rb              # Views::Layout: HTML5 shell (HTMX CDN, Tailwind CSS) shared by every feature
│   ├── home.rb                # Views::Home
│   ├── not_found.rb           # Views::NotFound
│   └── ui/                    # Shared base components (wireframe style)
│       ├── button.rb          # Views::UI::Button
│       ├── input.rb           # Views::UI::Input
│       ├── card.rb            # Views::UI::Card
│       ├── badge.rb           # Views::UI::Badge (e.g., for status)
│       └── modal.rb           # Views::UI::Modal (Native HTML5 <dialog> + Popover API)
├── test/                      # Minitest + rack-test (uses <app>_test database, RACK_ENV=test)
│   ├── app_config_test.rb
│   ├── web/                   # One file per URL prefix (root_test.rb, auth_test.rb, ...)
│   ├── models/                # One file per model (+ database_test.rb)
│   └── views/                 # Component tests
└── features/                  # ISOLATED FEATURES (installed as plain Ruby files by the bare-rb CLI)
    ├── auth/                  # Feature 1: Authentication (Rodauth + Phlex views)
    ├── ai_chat/               # Feature 2: AI Chat with SSE Streaming
    └── pwa/                   # Feature 3: PWA Manifest & Service Worker endpoints
```
Each feature is a small Roda app in the "Small Applications" layout under its own namespace, e.g. `features/auth/{app.rb, auth.rb, models.rb, models/, views/, extensions/}` defining `Features::Auth::App` and the public methods of `Features::Auth` (in `auth.rb`). `app.rb` loads every `extensions/*.rb` at its end.

`bundle exec bare list` shows the installable features and their extensions, marking the installed ones. Both commands below only create new files and abort without writing anything if any of them already exists; then run `bundle exec rake db:migrate test`.
- `bundle exec bare add <feature>` creates `features/<name>/`, timestamped `migrate/*.rb`, `routes/<prefix>.rb` and `test/web/<prefix>_test.rb`.
- `bundle exec bare extend <feature> <extension>` (e.g. `auth jwt`) adds `features/<name>/extensions/<extension>.rb`, its migrations and tests to an installed feature. The setup notes at the top of that file list the gems to `bundle add`, environment variables and optional Host glue.

To remove a feature or extension, delete its files by hand (`git` shows what `bare` created), remove the Host glue that references it (`routes/`, `helpers/`), and add a new migration that drops its tables. Never delete or edit migrations that already ran.

## 4. Architecture & Isolation Rules (CRITICAL FOR AI AGENTS)
1. **Zero Cross-Feature Imports:** Code inside `features/ai_chat/` MUST NEVER reference constants, models, or routes from `features/auth/`.
2. **Database Isolation:** Each feature only queries its own PostgreSQL tables (e.g., `ai_chat_threads`, `ai_chat_messages`). Features link data using a loose `account_id` (integer/bigint) passed by the Host without cross-feature foreign keys.
3. **Public API on the Feature:** A feature exposes its public API only as `def self.<method>` methods on its top-level namespace, defined in `features/<name>/<name>.rb` (e.g. `Features::Auth.find_account(account_id)`), or by an extension in `features/<name>/extensions/<extension>.rb`. These methods return plain Ruby values only: frozen Hashes (`{ id: 1, email: "..." }`), Arrays of them, Strings, Integers, `true`/`false` or `nil` — NEVER `Sequel::Model` instances or datasets. `Sequel::Model` classes stay private to their feature.
4. **Host Glue Only:** Only the Host (`class App` in `app.rb` and the files it loads: `routes/<prefix>.rb` for per-feature glue before `r.run`, `helpers/context.rb` for `context`) may talk to two features at once and pass a result from one to another, via Rack `env['app.context']`. `env['app.context']` is a frozen Hash built by the Host; features only read it, using `env.fetch("app.context")` so a missing or misspelled key fails loudly. Features never call each other's public methods.
   - **Session:** The Host owns the session (`plugin :sessions` in `app.rb`). `Features::Auth` writes `session["account_id"]` on login; the Host's `context` turns it into `env['app.context'][:account_id]`. Other features read only `env['app.context']`, never the session.
   - **End-to-End Demo Flow:** `Host` extracts `account_id` from `Features::Auth`, and passes `{ account_id: 1 }` inside `env['app.context']` to `Features::AIChat`.
   - **Security headers:** The Host adds `SECURITY_HEADERS` to every response, including those returned by features via `r.run`, in an `after` hook (Roda `:default_headers` does not reach sub-apps).
5. **Shared UI Only:** Features CAN use `Views::Layout` and base components (`Views::UI::Button`, `Views::UI::Input`, etc.) to maintain a unified wireframe look. Inside a feature, always write the top-level form `::Views::UI::Button`: a feature's own `Views` namespace (e.g. `Features::Auth::Views`) shadows the top-level one. `Views::UI::*` is therefore a contract shared with features: every feature's tests render each of its views, so `bundle exec rake test` fails if a component, argument or variant it uses is removed or renamed. Run the tests after changing anything in `views/ui/`.
6. **100% Phlex Views:** Every view must be a `Phlex::HTML` class. Never generate `.erb` or `.html` files for views. Use HTMX attributes (`hx_post`, `hx_target`, `hx_swap: "innerHTML transition:true"`) directly inside Phlex components.

## 5. UI/UX Guidelines (Raw Tailwind Wireframe)
- Use a strict **Lo-Fi / Brutalist Wireframe** palette: `bg-white`, `text-black`, `border-black` or `border-zinc-300`, `bg-zinc-100` for hover states.
- Keep Tailwind classes minimal and structural (`flex`, `grid`, `gap-4`, `p-4`, `border`).
- Enable `hx_boost: "true"` and View Transitions (`hx_swap: "innerHTML transition:true"`) on the main container in `Views::Layout`.

## 6. Code Patterns & Examples

### `config.ru` Boot Pattern (with YJIT & Falcon)
```ruby
# frozen_string_literal: true
# Run with: bundle exec falcon serve --bind http://localhost:9292

RubyVM::YJIT.enable if defined?(RubyVM::YJIT)

require_relative "app"

run App.freeze.app
```

### Mounting a Feature (`routes/<prefix>.rb`)
`app.rb` loads every `routes/*.rb` and dispatches with `r.hash_branches`, so mounting a feature means adding one file, never editing `app.rb`:
```ruby
# routes/chat.rb
require_relative "../features/ai_chat/app"

class App
  hash_branch("chat") do |r|
    r.run Features::AIChat::App
  end
end
```

### Mounting One Feature Twice (scoped instances)
To get e.g. a front-office and a back-office chat from the same feature, do NOT copy or rename the feature. Mount it under a second prefix and let the Host pass the difference in `env['app.context']`; the feature stores it in a `scope` column and filters every query by it:
```ruby
# routes/admin_chat.rb
require_relative "../features/ai_chat/app"

class App
  hash_branch("admin_chat") do |r|
    env["app.context"] = env.fetch("app.context").merge(chat_scope: "backoffice").freeze
    r.run Features::AIChat::App
  end
end
```
Copy the feature directory (new namespace, new tables) only when the two instances need different code.

### `db.rb` PostgreSQL + Falcon Fiber Pattern
```ruby
# frozen_string_literal: true

require "sequel"
require_relative "app_config"

# Track connections per Fiber (Falcon) instead of per Thread. Load before connecting.
# NOTE: `fiber_concurrency: true` is NOT a Sequel.connect option and is silently ignored.
Sequel.extension :fiber_concurrency

# macOS: libpq's GSSAPI probe crashes inside processes forked by Falcon.
driver_options = RUBY_PLATFORM.include?("darwin") ? { gssencmode: "disable" } : {}

DB = Sequel.connect(
  ENV.fetch("DATABASE_URL") { AppConfig.default_database_url(:development) },
  driver_options:
)
DB.extension :pg_json
```

### Standard Sequel Migration Pattern (`migrate/`)
Always generate the file with `bundle exec rake db:new_migration[create_ai_chat_threads]`. Never use sequential numbers (`001_`): features are installed independently and in any order, so only UTC timestamps guarantee unique, collision-free filenames.
Tables of long-lived records get `created_at` and `updated_at` (`null: false`, default `Sequel::CURRENT_TIMESTAMP`); short-lived token tables (with their own `deadline`) and pure join tables do not. `updated_at` is maintained by a `BEFORE UPDATE` trigger on the shared `set_updated_at()` function, so it also works for plain dataset updates. Features are installed independently, so each migration that needs the function creates it with `CREATE OR REPLACE` and never drops it.
```ruby
# migrate/20261113120100_create_ai_chat_threads.rb
Sequel.migration do
  up do
    run <<~SQL
      CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
      BEGIN
        NEW.updated_at = CURRENT_TIMESTAMP;
        RETURN NEW;
      END;
      $$ LANGUAGE plpgsql
    SQL

    create_table(:ai_chat_threads) do
      primary_key :id
      Bignum :account_id, null: false, index: true
      String :title
      DateTime :created_at, null: false, default: Sequel::CURRENT_TIMESTAMP
      DateTime :updated_at, null: false, default: Sequel::CURRENT_TIMESTAMP
    end

    run "CREATE TRIGGER set_updated_at BEFORE UPDATE ON ai_chat_threads " \
        "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
  end

  down do
    drop_table(:ai_chat_threads)
  end
end
```

### Roda + Phlex Route Pattern
```ruby
module Features
  module AIChat
    class App < Roda
      route do |r|
        context = env.fetch("app.context")

        r.root do
          Views::ChatRoom.new(account_id: context[:account_id]).call
        end
      end
    end
  end
end
```

### Feature Public API Pattern (`features/<name>/<name>.rb`)
```ruby
module Features
  module Auth
    # Public API: plain values only, never Sequel::Model instances.
    def self.find_account(account_id)
      account = Account[account_id]
      account && { id: account.id, email: account.email }.freeze
    end
  end
end
```

### Rodauth + Phlex Override Pattern (`features/auth/app.rb`)
With `render: false` there are no ERB templates, so every view of every enabled Rodauth feature must be overridden (Rodauth raises otherwise). Enabling a new Rodauth feature (e.g. `:verify_account`) means adding its `*_view` methods, `*_email_body` and a Phlex view. Every `*_view` goes through `render_page`, which extensions may wrap (`auth/jwt` answers JSON requests with JSON).
```ruby
opts[:sessions_convert_symbols] = true   # Host session is JSON: string keys

plugin :rodauth, render: false do
  enable :login, :logout, :create_account, :reset_password
  db DB
  prefix { request.script_name }          # works under any mount point
  login_view { render_page(Views::Login) }
  create_account_view { render_page(Views::Register) }
  # ... logout_view, reset_password_request_view, reset_password_view, reset_password_email_body
  auth_class_eval do
    def render_page(view) = view.new(rodauth: self).call
  end
end
```
Forms posting to Rodauth use `hx_boost: "false"`: htmx does not swap 4xx responses, which would hide validation errors.

## 7. Environment Variables
`AppConfig.env_var(name, development:)` returns `ENV[name]`, falls back to a development value outside production, and raises at boot when it is missing in production. Never commit real secrets.
- `RACK_ENV` — `development` (default), `test` or `production`.
- `DATABASE_URL` — defaults to `postgres://localhost/<app>_development` (`_test` in tests).
- `SESSION_SECRET` — at least 64 bytes (`ruby -rsecurerandom -e 'puts SecureRandom.base64(64)'`).
- `RODAUTH_HMAC_SECRET` — Auth feature; signs password reset keys.
- `APP_DOMAIN` — Auth feature; host name in e-mailed links.
- `JWT_SECRET` — `auth/jwt` extension; signs access tokens (at least 64 bytes).
- `SMTP_ADDRESS`, `SMTP_PORT` (587), `SMTP_USERNAME`, `SMTP_PASSWORD` — production mail delivery.
