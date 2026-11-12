# AGENTS.md - Project Architecture & AI Coding Rules

## 1. Project Overview & Philosophy
We are building a modular, AI-first web application ecosystem in Ruby.
- **Core Philosophy:** Explicit over implicit, zero framework magic, 100% Ruby (Backend + Views), No-Build Frontend (Zero custom JS), Strict Module Isolation.
- **Architecture Pattern:** "Host & Modules" (Modular Monolith). Modules are completely independent Roda applications that DO NOT know about each other. Only the `Host` application mounts modules and passes context between them.

## 2. Tech Stack (Strict Constraints)
- **Language:** Ruby 4.0+ (with `YJIT` enabled at boot for sub-millisecond Roda + Phlex execution)
- **Web Routing / Framework:** `Roda` (Routing tree architecture, Server-Sent Events streaming support)
- **Database ORM:** `Sequel` (SQLite for dev/MVP, PostgreSQL ready)
- **Authentication:** `Rodauth` (running inside an isolated Auth module)
- **Views / Components:** `Phlex` (`phlex` gem - HTML written in 100% pure Ruby classes, **NO `.erb` files allowed**)
- **Styling:** `TailwindCSS` (via standalone CLI / `tailwindcss-ruby`, wireframe/lo-fi black & white aesthetic)
- **Interactivity & Animations:** `HTMX` (via CDN, including `htmx-ext-sse` for AI streaming) + Native HTML5 (`<dialog>`, Popover API, View Transitions API). **NO Node.js, NO package.json, NO custom JS files** (except a static `service-worker.js` for PWA).

## 3. Directory Structure
```text
/
├── AGENTS.md                  # AI Agent instructions & specification (this file)
├── config.ru                  # Rack entry point (enables RubyVM::YJIT and runs Host::App)
├── Gemfile                    # Dependencies (roda, sequel, rodauth, phlex, tailwindcss-ruby, etc.)
├── db/
│   ├── migrations/            # Host & Module Sequel migrations
│   └── db.rb                  # Sequel DB connection setup
├── host/
│   ├── app.rb                 # Main Host Roda Application (mounts modules, handles glue code)
│   ├── context.rb             # Request context passed from Host to Modules (user_id, plan, etc.)
│   └── ui/                    # Shared Base Phlex UI Components (Wireframe style)
│       ├── layout.rb          # Main HTML5 Layout (includes HTMX CDN, Tailwind CSS, PWA manifest)
│       ├── button.rb          # Host::UI::Button
│       ├── input.rb           # Host::UI::Input
│       ├── card.rb            # Host::UI::Card
│       ├── badge.rb           # Host::UI::Badge (e.g., for credits/plan status)
│       └── modal.rb           # Host::UI::Modal (Native HTML5 <dialog> + Popover API)
└── modules/                   # ISOLATED MODULES (Injected via MCP)
    ├── auth/                  # Module 1: Authentication (Rodauth + Phlex views)
    ├── billing/               # Module 2: Subscriptions & Stripe Webhooks
    ├── ai_chat/               # Module 3: AI Chat with SSE Streaming & Credit Usage
    └── pwa/                   # Module 4: PWA Manifest & Service Worker endpoints
```

## 4. Architecture & Isolation Rules (CRITICAL FOR AI AGENTS)
1. **Zero Cross-Module Imports:** Code inside `modules/ai_chat/` MUST NEVER reference constants, models, or routes from `modules/auth/` or `modules/billing/`.
2. **Database Isolation:** Each module only queries its own prefixed tables (e.g., `auth_accounts`, `billing_customers`, `ai_chat_threads`, `ai_chat_messages`). Modules link data using a loose `account_id` (integer/UUID) passed by the Host.
3. **Host Glue Code & Context:** All inter-module communication happens in `host/app.rb` via Rack `env['host.context']`.
   - **End-to-End Demo Flow:** `Host` extracts `user_id` from `Modules::Auth`, checks subscription status via `Modules::Billing` (`plan: "free" | "pro"`), and passes `{ user_id: 1, is_pro: true, upgrade_url: "/billing" }` inside `env['host.context']` to `Modules::AIChat`.
4. **Shared UI Only:** Modules CAN use `Host::UI::Layout` and base components (`Host::UI::Button`, `Host::UI::Input`, etc.) to maintain a unified wireframe look.
5. **100% Phlex Views:** Every view must be a `Phlex::HTML` class. Never generate `.erb` or `.html` files for views. Use HTMX attributes (`hx_post`, `hx_target`, `hx_swap: "innerHTML transition:true"`) directly inside Phlex components.

## 5. UI/UX Guidelines (Raw Tailwind Wireframe)
- Use a strict **Lo-Fi / Brutalist Wireframe** palette: `bg-white`, `text-black`, `border-black` or `border-zinc-300`, `bg-zinc-100` for hover states.
- Keep Tailwind classes minimal and structural (`flex`, `grid`, `gap-4`, `p-4`, `border`).
- Enable `hx_boost: "true"` and View Transitions (`hx_swap: "innerHTML transition:true"`) on the main container in `Host::UI::Layout`.

## 6. Code Patterns & Examples

### `config.ru` Boot Pattern (with YJIT)
```ruby
# frozen_string_literal: true

RubyVM::YJIT.enable if defined?(RubyVM::YJIT)

require_relative "host/app"
run Host::App.freeze.app
```

### Roda + Phlex Route Pattern
```ruby
module Modules
  module AIChat
    class App < Roda
      route do |r|
        context = env['host.context'] || {}

        r.root do
          Views::ChatRoom.new(
            user_id: context[:user_id],
            is_pro: context[:is_pro],
            upgrade_url: context[:upgrade_url]
          ).call
        end
      end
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

## 7. MVP Implementation Roadmap

### Phase 1: Host Skeleton & Base UI
- [ ] Setup `Gemfile`, `config.ru` (with `RubyVM::YJIT.enable`), and `db/db.rb` with Sequel (SQLite).
- [ ] Create `Host::UI::Layout` in Phlex (HTML5 boilerplate, HTMX CDN + SSE extension, Tailwind CSS link, `<main hx-boost="true">`).
- [ ] Create base Phlex wireframe components: `Button`, `Input`, `Card`, `Badge`, `Modal` (using native `<dialog>`).
- [ ] Create `Host::App < Roda` with basic routing and `env['host.context']` initialization.

### Phase 2: Module 1 - `Modules::Auth` (Rodauth + Phlex)
- [ ] Create Sequel migration for `accounts` and `account_password_hashes`.
- [ ] Create `Modules::Auth::App < Roda` configuring `:rodauth` plugin (`:login`, `:logout`, `:create_account`, `:reset_password`).
- [ ] Override default Rodauth views using Phlex classes (`Modules::Auth::Views::Login`, `Register`, `ResetPassword`).
- [ ] Mount `Modules::Auth::App` inside `Host::App` at `/auth` and populate `env['host.context'][:user_id]`.

### Phase 3: Module 2 - `Modules::Billing` (Subscriptions)
- [ ] Create Sequel migration for `billing_customers` (`account_id`, `stripe_customer_id`, `plan`, `status`).
- [ ] Expose a simple Ruby service method `Modules::Billing.pro_member?(account_id)` for the Host to query.
- [ ] Create `Modules::Billing::App < Roda` with routes:
  - `GET /` (Pricing wireframe table & current subscription status in Phlex).
  - `POST /checkout` (Mock/Stripe upgrade action via HTMX that switches plan to `pro`).
  - `POST /webhooks` (Webhook receiver updating `billing_customers`).
- [ ] Mount in `Host::App` at `/billing`.

### Phase 4: Module 3 - `Modules::AIChat` (Streaming Chat & Credit Limit)
- [ ] Create Sequel migration for `ai_chat_threads`, `ai_chat_messages`, and `ai_chat_usage` (`account_id`, `messages_count`).
- [ ] Create `Modules::AIChat::App < Roda` with routes:
  - `GET /` (Wireframe chat interface in Phlex showing message history and remaining free credits badge).
  - `POST /messages` (Validates credit limit: if `!context[:is_pro]` and `messages_count >= 3`, returns an HTMX prompt with `context[:upgrade_url]`; otherwise saves user message and triggers response).
  - `GET /stream/:message_id` (Uses Roda `:streaming` plugin to stream AI response chunks via Server-Sent Events `text/event-stream` into the Phlex/HTMX chat bubble).
- [ ] Mount in `Host::App` at `/chat`.

### Phase 5: Module 4 - `Modules::PWA`
- [ ] Create `Modules::PWA::App < Roda` serving dynamic `/manifest.json`, static `/service-worker.js`, and a Phlex `/offline` view.

### Phase 6: MCP Server (Delivery Mechanism)
- [ ] Build a Ruby MCP server exposing tools: `list_modules`, `install_module(name)`, and `get_mounting_instructions(name)`.
