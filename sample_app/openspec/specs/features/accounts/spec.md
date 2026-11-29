# features/accounts Specification

## Purpose

TBD - created by archiving change add-password-auth-and-posts. Update Purpose after archive.

## Requirements

### Requirement: Account pages and forms

The feature SHALL export its `APIRouter` named `router` from its routes package and serve full HTML pages in the shared layout. `GET /register`, `GET /login`, and `GET /forgot-password` SHALL return 200 and show the corresponding form. Visitors SHALL be able to navigate between those flows. All account POST requests SHALL require CSRF protection. Account forms SHALL use `Cache-Control: no-store` and opt out of HTMX boosting and history caching.

#### Scenario: Forms are accessible from account pages
- **WHEN** a visitor requests the registration, sign-in, or recovery page
- **THEN** the page includes a labelled form with a CSRF token
- **AND** the sign-in page links to registration and password recovery

#### Scenario: Account writes require CSRF
- **WHEN** any account POST is submitted with a missing or invalid CSRF token
- **THEN** it returns 403 with no account, session, or reset side effects

### Requirement: Validate account form fields

After CSRF and rate-limit checks, account forms SHALL return 422 HTML for invalid fields, except for the reset token. Recovery, registration, and sign-in SHALL trim and lowercase addresses and accept an ASCII dot-atom local part of up to 64 characters, a DNS-style domain with at least two labels, and a combined length of up to 254 characters. Redirect destinations SHALL be fixed application paths.

#### Scenario: Address validation and normalization
- **WHEN** a form submits an address with surrounding spaces and mixed case or an invalid address
- **THEN** valid addresses are accepted in normalized form and invalid, missing, or repeated addresses get a 422 form response

### Requirement: Handle passwords safely

New passwords SHALL contain 15–128 characters, allowing spaces and Unicode. The feature SHALL preserve the exact password and use Argon2id for new hashes, running expensive password work off the event loop. Passwords SHALL never be echoed, logged, or stored in plaintext.

#### Scenario: Invalid credentials are not echoed
- **WHEN** a registration or reset form submits a password outside the allowed bounds or omits a required form field
- **THEN** it returns a 422 form with a validation message and without the submitted password
- **AND** no password hash is changed

### Requirement: Register with an email and password

`POST /register` SHALL accept fields `email` and `password`. A valid submission SHALL attempt to create one account with the normalized email and Argon2id hash. A duplicate address SHALL leave the existing account unchanged, including for concurrent requests. Both outcomes SHALL return a 303 to `/login` with no newly authenticated session and no public indication of which outcome occurred.

#### Scenario: Register and then sign in
- **WHEN** a visitor registers with a valid address and password and then signs in with those credentials
- **THEN** one account is created, registration redirects to sign-in, and sign-in succeeds

#### Scenario: Duplicate registration leaves the first account intact
- **WHEN** two valid submissions use equivalent addresses with different passwords, including simultaneous submissions
- **THEN** both receive the same redirect and only the winning submission's password can sign in

### Requirement: Sign in

`POST /login` SHALL accept fields `email` and `password` and use the same email normalization as registration. Correct credentials SHALL establish a session for that account and respond 303 to `/posts`. Sign-in SHALL serialize successful password verification and session issuance with the account's password reset. An unknown email or a wrong password SHALL yield the same generic 401 form response.

#### Scenario: A valid login opens the posts list
- **WHEN** a user submits the correct email and exact password
- **THEN** the feature establishes a fresh session and redirects to the private posts list

#### Scenario: Wrong passwords and unknown accounts have a common response
- **WHEN** sign-in fails for either reason within the rate limits
- **THEN** it verifies the supplied password against the account hash or a dummy Argon2id hash with the same parameters for an unknown address
- **AND** it returns the same status and generic error
- **AND** it issues no session

### Requirement: Sign out

`POST /logout` SHALL end the presented browser session and respond 303 to `/login` for any CSRF-valid submission, including an expired or revoked session.

#### Scenario: The user can sign out
- **WHEN** a signed-in browser submits the CSRF-protected sign-out form
- **THEN** it is redirected to sign-in and its former credential cannot access posts

### Requirement: Request password recovery

`POST /forgot-password` SHALL accept field `email`. A syntactically valid request that passes the source limit SHALL respond with the same 200 acknowledgement regardless of account existence, address quota, or eventual delivery result. If the address has remaining quota, lookup, issuance and delivery SHALL run after the acknowledgement.

#### Scenario: Recovery returns the same public acknowledgement
- **WHEN** a visitor submits known and unknown valid addresses within the source limit
- **THEN** both responses contain the same acknowledgement
- **AND** only the known account receives a link

### Requirement: Issue and deliver password reset links

For a known eligible address the feature SHALL generate a cryptographically random URL-safe token with at least 256 bits of entropy, commit only its SHA-256 digest and 30-minute expiration as an account grant, then send one plain-text link at `/reset-password?token=<token>` through the configured mail origin and transport. Unknown addresses SHALL cause no email or grant.

#### Scenario: A recovery link is issued for a known address
- **WHEN** the recovery work runs for an eligible known address
- **THEN** the grant digest and expiry are committed before mail delivery
- **AND** the link uses the configured application origin even if the request supplies a different host

#### Scenario: An SMTP failure does not disclose an account
- **WHEN** mail delivery fails
- **THEN** the acknowledgement remains the same, the error output excludes credentials and recipient, and a later eligible request can send a new link

### Requirement: Keep password reset tokens out of diagnostics

HTTP access logs, application logs, error diagnostics, and HTML page titles SHALL omit raw password reset tokens in every environment. The `mail` capability SHALL deliver the full reset link through its existing channel for `APP_ENV`. The token MAY appear on stdout only in the reset email printed by `mail` in `APP_ENV=development`.

#### Scenario: Development delivery preserves the link and diagnostics omit the token
- **WHEN** a password reset email is delivered in development and the visitor follows its link
- **THEN** the email printed to stdout contains a link that opens the reset form
- **AND** HTTP access logs, application logs, error diagnostics, and the reset page title omit the raw token

### Requirement: Display reset form

`GET /reset-password?token=<token>` SHALL return a 200 HTML form for a current grant and a generic 400 HTML page for a missing, malformed, expired, or used grant. GET SHALL leave the grant usable. The reset page SHALL use `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.

#### Scenario: Reading a link preserves it
- **WHEN** a current grant is opened twice
- **THEN** both responses contain the reset form and its grant remains usable

### Requirement: Reset an account password

`POST /reset-password` SHALL accept `token` and `password` in the form body. A missing, repeated, or invalid token SHALL get the same generic 400 as the GET. For a valid submission it SHALL lock the associated account, recheck the grant and expiration, then atomically replace the hash, revoke all of that account's sessions and grants, and commit. It SHALL redirect 303 to `/login` without signing in the browser.

#### Scenario: Reset changes the password and revokes old access
- **WHEN** the visitor opens a valid link twice and submits a valid new password through either form
- **THEN** the POST succeeds once, the old password and all old sessions for the affected account stop working, and the new password works
- **AND** outstanding links for that account fail and unrelated accounts retain their access

#### Scenario: Invalid or expired links cannot reset a password
- **WHEN** the link is malformed, expired, reused, or expires between viewing and submitting the form
- **THEN** it receives the generic 400 response and the account is unchanged

#### Scenario: Concurrent reset attempts allow one winner
- **WHEN** concurrent requests submit eligible grants for the same account
- **THEN** exactly one password update succeeds and only the winning password can sign in

#### Scenario: Concurrent login cannot preserve an old password session
- **WHEN** a successful password reset overlaps a login using the previous password
- **THEN** either login finishes first and its credential is revoked by the reset or it fails after the reset
- **AND** after both requests finish no credential issued from the previous password remains usable

### Requirement: Clear only the reset account's active browser session

During a valid reset the feature SHALL resolve the presented browser session immediately before revoking the account's sessions. After commit it SHALL clear the signed cookie session only if the presented credential resolved to an active session for the account being reset. Otherwise it SHALL preserve the browser session state and complete the reset normally.

#### Scenario: Reset clears an active cookie for the same account
- **WHEN** the browser presents an active session for the account whose password is successfully reset
- **THEN** the successful response clears the cookie session and the former credential can no longer access protected routes

#### Scenario: Reset preserves an active session for another account
- **WHEN** the browser presents an active session for a different account during a successful password reset
- **THEN** that browser session remains authenticated as the other account after the reset

#### Scenario: Reset succeeds without an active browser session
- **WHEN** a visitor successfully resets a password while presenting an expired, revoked, malformed, or absent session credential
- **THEN** the reset preserves browser session state and redirects to `/login`
- **AND** the visitor gains no authenticated access through that browser session

#### Scenario: A failed reset commit leaves the browser session intact
- **WHEN** the reset transaction fails to commit while a matching active browser session is present
- **THEN** the response does not clear the cookie session

### Requirement: Throttle account abuse

The feature SHALL use PostgreSQL-backed fixed UTC windows shared by all application workers. It SHALL reserve allowance before expensive hashing, grant lookup, or mail work. Valid submissions count whether or not they succeed. Structurally invalid submissions consume source allowance.

#### Scenario: Default allowances apply
- **WHEN** a worker processes an account POST route with a source or address limit
- **THEN** the fixed-window allowances are

| POST route | Source allowance | Address allowance |
| --- | --- | --- |
| `/register` | 10 per hour | — |
| `/login` | 50 per 15 minutes | 10 per 15 minutes |
| `/forgot-password` | 20 per hour | 3 per hour |
| `/reset-password` | 30 per 15 minutes | — |

#### Scenario: Login allowance is shared
- **WHEN** concurrent clients or workers submit login requests for the same normalized address at the address limit
- **THEN** no more attempts reach password verification than the remaining address allowance
- **AND** rejected requests return 429 with `Retry-After` in seconds until the window ends

#### Scenario: Recovery throttling does not disclose membership
- **WHEN** a known address exhausts its address allowance before the source allowance
- **THEN** a further request receives the generic acknowledgement without another email
- **AND** an exhausted source receives 429 with `Retry-After` in seconds until the window ends, whether or not the address is known

#### Scenario: A subsequent window restores allowance
- **WHEN** an applicable limit has been reached and its window ends
- **THEN** a new eligible submission proceeds under the new window

### Requirement: Rate limit keys and retention

The feature SHALL use normalized email addresses for address keys and server-resolved client addresses for source keys, with a shared fallback when the client address is absent. It SHALL persist namespaced SHA-256 key digests. Expired counters, grants, and sessions SHALL be eligible for cleanup during normal account operations.

#### Scenario: Rate limits use normalized addresses
- **WHEN** one client submits two variants of the same normalized email and another request has no client address
- **THEN** the variants share the address bucket and the request without a client address uses the fallback source bucket
