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
