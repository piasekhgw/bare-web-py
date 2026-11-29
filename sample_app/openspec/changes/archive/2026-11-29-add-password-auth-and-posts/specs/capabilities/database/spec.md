## ADDED Requirements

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
