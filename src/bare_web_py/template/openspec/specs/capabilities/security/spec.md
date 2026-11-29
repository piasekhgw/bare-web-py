# capabilities/security Specification

## Purpose

Provides CSRF protection for state-changing HTML form and htmx requests.

## Requirements

### Requirement: CSRF token
`csrf_token(request)` SHALL return the random URL-safe token of the session, creating and storing it on first use.

#### Scenario: One token per session
- **WHEN** `csrf_token` is called twice in the same session
- **THEN** both calls return the same token

#### Scenario: Sessions get different tokens
- **WHEN** `csrf_token` is called in two different sessions
- **THEN** the tokens differ

### Requirement: CSRF verification
The dependency `require_csrf` SHALL answer 403 unless the `X-CSRF-Token` header, or when the header is absent the `_csrf` form field, equals the token of the session, compared in constant time. A supplied token with non-ASCII characters SHALL be treated as invalid.

#### Scenario: A valid header
- **WHEN** a request carries the session's token in the `X-CSRF-Token` header
- **THEN** the request is accepted

#### Scenario: A valid form field
- **WHEN** a form request carries the session's token in the `_csrf` field
- **THEN** the request is accepted

#### Scenario: A missing or wrong token
- **WHEN** a request carries no token or a token other than the session's
- **THEN** the answer is 403

#### Scenario: A session without a token
- **WHEN** the session has no token
- **THEN** every request is answered with 403

#### Scenario: Non-ASCII token
- **WHEN** the request carries a non-ASCII token in the selected field or header
- **THEN** the answer is 403, even if a valid form token accompanies the invalid header
