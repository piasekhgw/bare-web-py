# capabilities/auth_session Specification

## Purpose

TBD - created by archiving change add-password-auth-and-posts. Update Purpose after archive.

## Requirements

### Requirement: Issue a revocable session

The capability SHALL export `async start_session(request: Request, session: AsyncSession, account_id: UUID) -> None`. The caller SHALL supply an open transaction and a verified account whose row it holds locked. The function SHALL issue a fresh cryptographically random URL-safe credential with at least 256 bits of entropy and an absolute 24-hour lifetime. It SHALL commit issuance and revocation of the presented credential before replacing the signed cookie contents.

#### Scenario: Sign-in rotates browser state
- **WHEN** a caller issues a session for a verified account
- **THEN** the browser receives a fresh credential and no prior CSRF state
- **AND** the database stores the new credential only as its SHA-256 digest and records a fixed expiration
- **AND** replay of the replaced browser credential fails

#### Scenario: Failure does not issue a cookie
- **WHEN** issuing the session fails before commit
- **THEN** the database error propagates and browser state is not changed

### Requirement: Resolve current identity

The capability SHALL export `async require_account_id(request: Request, session: SessionDep) -> UUID` and `AccountIdDep = Annotated[UUID, Depends(require_account_id)]`. The dependency SHALL return the owner ID only for an unexpired credential present in the signed cookie and matching a stored digest. It SHALL raise an `HTTPException` with status 303 and `Location: /login` for missing, malformed, expired, or revoked credentials.

#### Scenario: A current session identifies its owner
- **WHEN** a route calls the dependency with a valid current credential
- **THEN** the dependency returns its account ID and uses the supplied request session without committing or extending the expiration

#### Scenario: An unusable session requires sign-in
- **WHEN** a protected route receives a missing, malformed, expired, or revoked credential
- **THEN** the response is a 303 to `/login`

### Requirement: Revoke the browser session

The capability SHALL export `async end_session(request: Request, session: AsyncSession) -> None`. It SHALL remove the presented credential's digest if present, commit any revocation before clearing the signed cookie session, and leave other browser sessions active. Repeated calls with absent or stale credentials SHALL be safe. If revocation fails, the error propagates and the cookie is left intact.

#### Scenario: Logout invalidates the presented credential
- **WHEN** the current browser session is ended
- **THEN** the cookie session is cleared, replay of that credential fails, and another browser remains signed in

#### Scenario: Missing and stale credentials are safe
- **WHEN** the function is called with an absent or previously revoked credential
- **THEN** it clears browser session state without affecting other sessions
