## Context

The app already includes a shared HTML layout, signed browser cookies, CSRF protection, SMTP mail, PostgreSQL session access, and the Argon2 backend for pwdlib. The application is a browser app with form submissions and redirects. The public contracts and HTTP outcomes live in the module specs. The draft graph records direct module dependencies.

## Goals / Non-Goals

**Goals**

- Let a visitor register, sign in, sign out, or request a link to set a new password.
- Let each signed-in user view, create, edit, and delete their own posts.
- Test the database upgrade and the authorization, validation, recovery, and concurrency boundaries.

**Non-Goals**

- Email verification, MFA, social sign-in, and account management beyond password recovery.
- A public feed, per-post detail page, sharing, attachments, or rich-text formatting.

## Decisions

- Use the normalized email address as the sign-in identifier. The MVP accepts conventional ASCII email addresses and treats case variants as the same account. Registration leads to the sign-in page. The login form supports password managers and accepts the full password without normalization.
- Use pwdlib with Argon2id, off the event loop. Keep a random browser session credential in the existing signed cookie and only its digest in PostgreSQL. This makes logout and reset effective even if an old cookie is copied. Reset and successful sign-in serialize on the account row so a reset cannot leave a newly issued session based on the old password.
- Issue recovery links from the configured mail origin. Generate and send the link after the generic acknowledgement, using an in-process background task with a fresh database session. Commit the grant before attempting SMTP. Delivery is best effort and a failed send can be followed by a new request when permitted by the rate limit. A reset atomically changes the hash, consumes outstanding grants for the account, and revokes its sessions.
- Use the existing `mail` delivery channels for complete messages. Development prints the email on stdout, tests use the outbox, and production uses SMTP. Only the printed email carries the token on development stdout. HTTP access logs, application logs, and error diagnostics omit the raw token even when they also use stdout.
- Resolve the browser's active account via `require_account_id` in the reset transaction before revoking the reset account's sessions. The dependency's sign-in redirect means there is no active browser session for this purpose. Clear the browser session after a successful commit only if the resolved account matches the reset account. This preserves another account's login and keeps expired or revoked credentials unusable.
- Persist rate limits in PostgreSQL so they are shared across workers. Base source limits on the server-resolved client address, with a shared fallback for missing addresses. Use trusted proxy configuration when deployed behind a reverse proxy. Reserve allowance in short independent transactions before password hashing or mail work. Use bounded fixed windows in UTC and remove expired counters and credentials during normal account operations. There is no scheduled job for this change.
- Keep account workflows in the accounts feature. The session capability handles credential issuance, resolution, and revocation. Posts queries are scoped by the authenticated account ID. Accounts and posts own their feature transactions unless the session capability explicitly commits an operation. Add authorization at the feature boundary and keep bootstrap free of business logic.
- Use full HTML form navigation for the account and post flows, with successful writes followed by a 303. This preserves browser behavior for validation errors and redirects without requiring client scripts.

## Risks / Trade-offs

- A process restart can interrupt email delivery after acknowledgement. A new reset request can issue another independent grant.
- A fixed window allows bursts across a window boundary and source limits can affect users sharing an address. The email and source buckets limit different types of abuse.
- The private list returns all of a user's posts. Pagination can be specified when volumes warrant it.
- Production requires HTTPS and the existing session and mail configuration. The reverse proxy or upstream access logger must omit or redact the reset `token` query value.

## Migration Plan

Add a single revision after the current head. Verify an upgrade from an empty database and from the current head, preservation of pre-existing schema objects, offline SQL generation, and downgrade. Run the migration before serving the new routes. Downgrading this revision removes the new data, so take a backup before any production downgrade.

## References

- [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [OWASP Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)
