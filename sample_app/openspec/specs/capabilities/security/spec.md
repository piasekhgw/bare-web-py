# capabilities/security Specification

## Purpose

Provides the signed-in account of the signed cookie session and CSRF protection for state-changing HTML form and htmx requests.

## Requirements

### Requirement: Current account
`current_account_id(request)` SHALL return the integer `account_id` stored in the session, or `None` when the session holds no integer `account_id`; `CurrentAccountId` SHALL be `Annotated[int | None, Depends(current_account_id)]`.

#### Scenario: A signed-in session
- **WHEN** the session holds `account_id` 7
- **THEN** the current account id is 7

#### Scenario: An anonymous session
- **WHEN** the session holds no `account_id` or a value that is not an integer
- **THEN** the current account id is `None`

### Requirement: CSRF token
`csrf_token(request)` SHALL return the random URL-safe token of the session, creating and storing it on first use.

#### Scenario: One token per session
- **WHEN** `csrf_token` is called twice in the same session
- **THEN** both calls return the same token

#### Scenario: Sessions get different tokens
- **WHEN** `csrf_token` is called in two different sessions
- **THEN** the tokens differ

### Requirement: CSRF verification
The dependency `require_csrf` SHALL answer 403 unless the `X-CSRF-Token` header, or when the header is absent the `_csrf` form field, equals the token of the session, compared in constant time.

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
