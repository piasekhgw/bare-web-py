# AGENTS.md - Application Architecture & AI Coding Rules

## 1. Project Overview & Philosophy
This application was scaffolded by **`bare-rb`** (`bare new`) — a modular, AI-first web application ecosystem in Ruby.
- **Core Philosophy:** Explicit over implicit, zero framework magic, 100% Ruby (Backend + Views), No-Build Frontend (Zero custom JS), Strict Feature Isolation.
- **Architecture Pattern:** "Host & Features" (Modular Monolith). Features are completely independent Roda applications that DO NOT know about each other. Only the Host (the root `App` in `app.rb`) mounts features and passes context between them.
- **You Own the Code:** All files, including `features/`, are plain, editable Ruby files in this repository, so AI agents have 100% context visibility. The `bare-rb` gem is only a **`:development` group CLI & MCP Server tool** (`require: false`) that scaffolded the Host and installs features into `/features/`. It is never loaded at runtime, and it never updates files behind your back.

## 2. Tech Stack (Strict Constraints)
- **Language:** Ruby 4.0+ (with `YJIT` enabled at boot for sub-millisecond Roda + Phlex execution)
- **Application Server:** `Falcon` (Fiber-based async Rack server supporting HTTP/2 and thousands of non-blocking concurrent SSE streams for AI workloads)
- **Web Routing / Framework:** `Roda` (Routing tree architecture, Server-Sent Events `:streaming` support)
- **Database & ORM:** `PostgreSQL` (both in dev and production) + `Sequel` ORM (`pg` gem, `Sequel.extension :fiber_concurrency` loaded before connecting for Falcon compatibility, standard Sequel migrations in `migrate/` named `<UTC YYYYMMDDHHMMSS>_<snake_case>.rb` and run by `Sequel::TimestampMigrator`).
- **Authentication:** `Rodauth` (running inside an isolated Auth feature on PostgreSQL)
- **Views / Components:** `Phlex` (`phlex` gem - HTML written in 100% pure Ruby classes, **NO `.erb` files allowed**)
- **Styling:** `TailwindCSS` (via standalone CLI / `tailwindcss-ruby`, wireframe/lo-fi black & white aesthetic)
- **Interactivity & Animations:** `HTMX` (via CDN pinned to exact versions with Subresource Integrity hashes, including `htmx-ext-sse` for AI streaming) + Native HTML5 (`<dialog>`, Popover API, View Transitions API). **NO Node.js, NO package.json, NO custom JS files** (except a static `service-worker.js` for PWA).

## 3. Directory Structure
Follows the Roda ["Large Applications" conventions](https://github.com/jeremyevans/roda/blob/master/doc/conventions.rdoc#large-applications), plus `features/`.
```text
/
├── AGENTS.md                  # AI Agent instructions & specification (this file)
├── app.rb                     # The Host: `App < Roda` (plugins, hash_branches, root route; loads routes/ and helpers/)
├── app_config.rb              # AppConfig::NAME — single source of the app name (DB names, titles)
├── config.ru                  # Rack entry point (enables RubyVM::YJIT and runs App on Falcon)
├── db.rb                      # Database connection only (fiber_concurrency extension), no models
├── models.rb                  # Requires db.rb and models/*.rb (`bundle exec irb -r ./models`)
├── Gemfile                    # Dependencies (falcon, roda, sequel, pg, rodauth, phlex; bare-rb in :development)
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
├── test/                      # Minitest + rack-test (uses <app>_test database)
│   ├── web/                   # One file per URL prefix (root_test.rb, auth_test.rb, ...)
│   ├── models/                # One file per model (+ database_test.rb)
│   └── views/                 # Component tests
└── features/                  # ISOLATED FEATURES (installed as plain Ruby files by the bare-rb CLI/MCP)
    ├── auth/                  # Feature 1: Authentication (Rodauth + Phlex views)
    ├── ai_chat/               # Feature 2: AI Chat with SSE Streaming
    └── pwa/                   # Feature 3: PWA Manifest & Service Worker endpoints
```
Each feature is a small Roda app in the "Small Applications" layout under its own namespace, e.g. `features/auth/{app.rb, auth.rb, models.rb, models/, views/}` defining `Features::Auth::App` and the public methods of `Features::Auth` (in `auth.rb`).

Install a feature with `bundle exec bare add <feature>` (run without a name to list them), then `bundle exec rake db:migrate test`. It only creates new files: `features/<name>/`, timestamped `migrate/*.rb`, `routes/<prefix>.rb` and `test/web/<prefix>_test.rb`; it aborts without writing anything if any of them already exists.

## 4. Architecture & Isolation Rules (CRITICAL FOR AI AGENTS)
1. **Zero Cross-Feature Imports:** Code inside `features/ai_chat/` MUST NEVER reference constants, models, or routes from `features/auth/`.
2. **Database Isolation:** Each feature only queries its own prefixed PostgreSQL tables (e.g., `auth_accounts`, `ai_chat_threads`, `ai_chat_messages`). Features link data using a loose `account_id` (integer/bigint) passed by the Host without cross-feature foreign keys.
3. **Public API on the Feature:** A feature exposes its public API only as `def self.<method>` methods on its top-level namespace, defined in `features/<name>/<name>.rb` (e.g. `Features::Auth.find_user(account_id)`). These methods return plain Ruby values only: frozen Hashes (`{ id: 1, email: "..." }`), Arrays of them, Strings, Integers, `true`/`false` or `nil` — NEVER `Sequel::Model` instances or datasets. `Sequel::Model` classes stay private to their feature.
4. **Host Glue Only:** Only the Host (`class App` in `app.rb` and the files it loads: `routes/<prefix>.rb` for per-feature glue before `r.run`, `helpers/context.rb` for `context`) may talk to two features at once and pass a result from one to another, via Rack `env['app.context']`. `env['app.context']` is a frozen Hash built by the Host; features only read it, using `env.fetch("app.context")` so a missing or misspelled key fails loudly. Features never call each other's public methods.
   - **End-to-End Demo Flow:** `Host` extracts `user_id` from `Features::Auth`, and passes `{ user_id: 1 }` inside `env['app.context']` to `Features::AIChat`.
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
Copy the feature directory (new namespace, new table prefix) only when the two instances need different code.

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
```ruby
# migrate/20261113120100_create_ai_chat_threads.rb
Sequel.migration do
  change do
    create_table(:ai_chat_threads) do
      primary_key :id
      Bignum :account_id, null: false, index: true
      String :title
      DateTime :created_at, default: Sequel::CURRENT_TIMESTAMP
    end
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
          Views::ChatRoom.new(user_id: context[:user_id]).call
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
    def self.find_user(account_id)
      account = Account[account_id]
      account && { id: account.id, email: account.email }.freeze
    end
  end
end
```

### Rodauth + Phlex Override Pattern
```ruby
plugin :rodauth do
  enable :login, :logout, :create_account, :reset_password

  login_view { Views::Login.new(rodauth: self).call }
  create_account_view { Views::Register.new(rodauth: self).call }
end
```
