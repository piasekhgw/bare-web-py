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

### Requirement: Database URL
The database URL SHALL be read from `DATABASE_URL` and normalized to the `postgresql+psycopg` scheme; without `DATABASE_URL` the local database `<app name>_<APP_ENV>` SHALL be used.

#### Scenario: A postgres URL uses psycopg
- **WHEN** `DATABASE_URL` is `postgres://user@db.example.com/app` or `postgresql://user@db.example.com/app`
- **THEN** the URL used is `postgresql+psycopg://user@db.example.com/app`

#### Scenario: The local default
- **WHEN** `DATABASE_URL` is not set and `APP_ENV` is `development`
- **THEN** the URL used is `postgresql+psycopg://localhost/<app name>_development`

### Requirement: Declarative base
`Base` SHALL be the SQLAlchemy declarative base of every model, with deterministic names for indexes, unique, check, foreign key and primary key constraints.

#### Scenario: Constraint names follow the naming convention
- **WHEN** a table with a primary key, a unique column and a foreign key is declared on `Base`
- **THEN** the constraints are named `pk_<table>`, `uq_<table>_<column>` and `fk_<table>_<column>_<referred table>`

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
