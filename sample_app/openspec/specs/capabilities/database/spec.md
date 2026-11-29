# capabilities/database Specification

## Purpose

Owns the whole application schema (SQLAlchemy models, constraints, indexes and Alembic migrations) and provides database session access to features and capabilities.

## Requirements

### Requirement: Session access
The capability SHALL export `Session`, an `async_sessionmaker[AsyncSession]` bound to the configured database with `expire_on_commit=False`; `get_session`, a FastAPI dependency that yields one `AsyncSession` per request and closes it afterwards; and `SessionDep`, equal to `Annotated[AsyncSession, Depends(get_session)]`.

#### Scenario: A session reaches the database
- **WHEN** a session opened with `Session()` executes `SELECT 1`
- **THEN** the result is 1

#### Scenario: The dependency yields a session
- **WHEN** `get_session()` is iterated
- **THEN** it yields one `AsyncSession` that can execute statements

### Requirement: Confidential database errors
The database capability SHALL omit bound parameter values from SQLAlchemy's formatted statement errors.

#### Scenario: Statement errors omit bound parameter values
- **WHEN** a statement with a bound value fails through `Session()`
- **THEN** SQLAlchemy's parameter section does not include that value

### Requirement: Database URL
`DATABASE_URL` SHALL accept PostgreSQL URLs with the `postgres` or `postgresql` scheme, with or without a driver suffix. The application and Alembic SHALL use `psycopg`, preserving the URL's connection components and options. A nonempty URL with a different scheme or without a scheme separator SHALL be rejected without displaying the configured value. When `DATABASE_URL` is unset or empty, the local database `<database name>_<APP_ENV>` SHALL be used, where `<database name>` is the project name with hyphens replaced by underscores.

#### Scenario: A postgres URL uses psycopg
- **WHEN** `DATABASE_URL` names a PostgreSQL database, including when it selects a driver such as `asyncpg`
- **THEN** the application uses the `postgresql+psycopg` scheme with the same connection components and options

#### Scenario: An unsupported database URL is rejected
- **WHEN** `DATABASE_URL` specifies a different database or omits the scheme separator
- **THEN** configuration fails without displaying the supplied value

#### Scenario: The local default
- **WHEN** `DATABASE_URL` is not set and `APP_ENV` is `development`
- **THEN** the URL used is `postgresql+psycopg://localhost/<database name>_development`

### Requirement: Declarative base
`Base` SHALL be the SQLAlchemy declarative base of every model. A model author can declare indexes and primary key, unique, foreign key and check constraints without supplying names. The same declarations allow migrations to address the same objects consistently.

#### Scenario: An unnamed check can be created and removed
- **WHEN** a migration creates a table with unnamed checks and then removes one of them
- **THEN** PostgreSQL enforces both checks before removal and continues enforcing the remaining check afterwards

### Requirement: Migrations
Migrations SHALL form a single chain of files named `<UTC timestamp YYYYMMDDHHMMSS>_<snake_case>.py` that upgrades an empty PostgreSQL database to head, downgrades it to base and renders as offline SQL.

#### Scenario: One head
- **WHEN** the migration scripts are loaded
- **THEN** there is exactly one head

#### Scenario: Timestamped file names
- **WHEN** the migration files are listed
- **THEN** every name matches `<YYYYMMDDHHMMSS>_<snake_case>.py`

#### Scenario: Upgrade and downgrade an empty database
- **WHEN** an empty database is upgraded to head, downgraded to base and upgraded to head again
- **THEN** every step succeeds and the database ends at head

#### Scenario: Offline SQL
- **WHEN** the migrations run in offline mode
- **THEN** they render SQL without connecting to a database

### Requirement: updated_at trigger function
The schema SHALL provide the trigger function `set_updated_at()`, which sets the `updated_at` column of an updated row to the current timestamp.

#### Scenario: An update sets updated_at
- **WHEN** a row of a table with the `set_updated_at` trigger is updated
- **THEN** its `updated_at` is the current transaction timestamp

### Requirement: Account records

The database capability SHALL export the SQLAlchemy model `Account` with non-null fields `id: UUID` (generated primary key), `email: str` (unique, lowercase ASCII, up to 254 characters, no surrounding whitespace), and `password_hash: str` (nonempty encoded password hash). PostgreSQL SHALL enforce uniqueness, normalization, length, and nullability.

#### Scenario: Accounts have unique normalized addresses
- **WHEN** a consumer inserts an account and then attempts to insert the same normalized address or an address containing uppercase characters
- **THEN** PostgreSQL rejects the conflicting or non-normalized row without changing the first account

### Requirement: Session and recovery records

The database capability SHALL export separate SQLAlchemy models `AuthSession` and `PasswordResetGrant`. Each has non-null fields `token_digest: str` (64 lowercase hex characters, primary key), `account_id: UUID` (foreign key to `Account.id` with delete cascade), and `expires_at: datetime` (PostgreSQL `timestamptz`). PostgreSQL SHALL enforce the digest format and index each table by `account_id` and by `expires_at`. Multiple rows per account are allowed.
#### Scenario: Credentials reference their owner
- **WHEN** a consumer inserts a session or grant pointing to a missing account or with an invalid digest
- **THEN** PostgreSQL rejects that row
- **AND WHEN** an account is deleted
- **THEN** its sessions and grants are removed

### Requirement: Rate limit records

The database capability SHALL export the SQLAlchemy model `AuthRateWindow`, with non-null fields `key_digest: str` (64 lowercase hex characters), `window_start: datetime`, `expires_at: datetime` greater than `window_start` (both PostgreSQL `timestamptz`), and `count: int` greater than zero. PostgreSQL SHALL enforce these constraints, use `(key_digest, window_start)` as the primary key, and index `expires_at`.

#### Scenario: Rate windows can be updated atomically
- **WHEN** concurrent transactions upsert the same counter key and window start
- **THEN** the counter has one row and can be incremented without a lost update
- **AND** an invalid count or expiration is rejected

### Requirement: Owned post records

The database capability SHALL export the SQLAlchemy model `Post` with non-null fields `id: UUID` (generated primary key), `author_id: UUID` (foreign key to `Account.id` with delete cascade), `title: str` (1–200 characters), `body: str` (1–10,000 characters), and `created_at: datetime`, `updated_at: datetime` (timezone-aware timestamps with database defaults). PostgreSQL SHALL enforce the length bounds and reject blank titles and bodies.

#### Scenario: Posts require an owner and content
- **WHEN** an insert references a missing author or includes blank or oversized content
- **THEN** PostgreSQL rejects the row
- **AND WHEN** an account with posts is deleted
- **THEN** its posts are removed

### Requirement: Post query index and timestamps

The schema SHALL index `(author_id, created_at DESC, id DESC)` and use the existing trigger function to set `updated_at` on an update.

#### Scenario: Editing preserves creation time
- **WHEN** a post is updated in a later transaction
- **THEN** its creation timestamp is preserved and its update timestamp is set to the update transaction time

### Requirement: Account and post migration

A new Alembic revision SHALL create the account, credential, rate-limit and post schema from the preceding head. It SHALL preserve existing schema objects and support downgrade to that head and offline rendering.

#### Scenario: Upgrade from the previous head
- **WHEN** a PostgreSQL database at the preceding head upgrades to the new head
- **THEN** the existing timestamp function remains usable and the new models can persist valid records

#### Scenario: Downgrade removes the new schema
- **WHEN** PostgreSQL downgrades from the new head to the preceding revision
- **THEN** the new tables are removed and the preceding schema still works
