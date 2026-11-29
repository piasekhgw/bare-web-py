## Context

Successful sign-in takes the user to `/posts`, which already groups account navigation and the sign-out control. Accounts store a normalized email, an internal UUID, and a password hash. The email is the existing account field intended for display on the profile.

## Goals

- Show users the stored email for the account identified by their current browser session.
- Make the profile reachable from the posts list and provide a link back.
- Keep the profile read-only and follow the application's existing conventions for private pages.

## Decisions

### Keep the profile in its own feature

The profile has its own HTTP entrypoint. The posts list links to its fixed URL and needs no import from the profile feature. The profile exports its router from `routes`, which the implementation scheduler registers through the generated registry.

### Read the email through the request session

Use `AccountIdDep` to resolve the signed-in account and `SessionDep` to read its current `Account.email` by `Account.id`. Project only the email so the profile query does not load password hashes. The request session closes normally without a commit, row lock, or session renewal. If the account disappears after session resolution, return the same sign-in redirect as for an unusable session. Database driver errors propagate to the existing application handler.

### Use the shared layout and private-page behavior

Render the profile with htpy and the shared UI. Mark the profile content as excluded from HTMX history snapshots, disable boosting for its links, and send `Cache-Control: no-store` with the HTML response. The posts list already disables boosting for its links, so navigation to the profile uses a full page load.

## Rollout

Implement and verify the two feature tasks in the feature phase, then let the scheduler regenerate the entrypoint registry and verify the assembled application. There are no database migrations or new packages.
