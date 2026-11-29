# features/profile Specification

## Purpose

TBD - created by archiving change add-user-profile. Update Purpose after archive.

## Requirements

### Requirement: Profile requires a current account

The profile feature SHALL export an `APIRouter` named `router` from its `routes` package via its literal `__all__` and expose `GET /profile`. Only the current browser session SHALL select the account. The route SHALL return 303 to `/login` for a missing, malformed, expired, or revoked credential before reading profile data, and for an account absent when queried.

#### Scenario: A request without a current session redirects to sign-in
- **WHEN** a browser with a missing, malformed, expired, or revoked credential requests `GET /profile`
- **THEN** it receives a 303 to `/login` with no account data in the response

#### Scenario: A missing account redirects to sign-in
- **WHEN** the session resolves to an account ID but the account is absent at the time of the profile read
- **THEN** the response is a 303 to `/login` with no account data in the response

### Requirement: Display the signed-in account email

`GET /profile` SHALL use the request's database session to read only the stored `Account.email` for the resolved `Account.id`. For an existing account it SHALL return 200 and show only the email as account data. The route SHALL leave account data and session validity unchanged.

#### Scenario: A signed-in user sees their stored email
- **WHEN** a signed-in user opens `/profile` while a second account exists, including with a query parameter identifying the second account
- **THEN** the response is 200 and shows the current account's stored email, without other accounts' data, internal account IDs, password hashes, or credentials
- **AND** loading the page leaves both accounts, the current session credential, and its stored expiration unchanged

### Requirement: Render private profile HTML

The profile page SHALL use the shared HTML layout with a `Profile` heading, a labelled `Email` value rendered as escaped plain text, and a `Back to posts` link to `/posts`. The response SHALL send `Cache-Control: no-store`. The page SHALL opt out of HTMX history caching and disable HTMX boosting on its links.

#### Scenario: The profile uses private HTML and links back to posts
- **WHEN** a signed-in account whose stored email contains an ampersand opens `/profile`
- **THEN** the shared layout renders the email as literal text with HTML escaping and the response has `Cache-Control: no-store`
- **AND** the profile content is excluded from HTMX history caching and its `Back to posts` link opens `/posts` as a full page
