## Why

The application needs a way for users to create an account, regain access when they forget their password, and manage their own posts after signing in.

## What Changes

- Add registration, sign-in, sign-out, and password reset by email.
- Add a private post list and HTML forms for creating, editing, and deleting posts.
- Replace the component showcase at `/` with links to registration, sign-in, and posts.
- Persist accounts, revocable sessions, one-time reset grants, rate-limit counters, and posts in PostgreSQL.

## Capabilities

### New Capabilities

- `capabilities/auth_session`: Issue, revoke, and resolve browser sessions.
- `features/accounts`: Provide the account and password recovery pages.
- `features/posts`: Provide private post management pages.

### Modified Capabilities

- `capabilities/database`: Add the ORM contracts and migration for authentication and posts.
- `features/home`: Link to the application's user-facing flows.

## Impact

PostgreSQL requires a new Alembic revision. Production reset email uses the configured application domain and SMTP transport. No new Python packages are required.
