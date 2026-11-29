## Why

Signed-in users need a place to check which email address is associated with their current account.

## What Changes

- Add a private, read-only profile page at `GET /profile` that displays the signed-in account's stored email address.
- Add a `Profile` link to the private posts list and a `Back to posts` link on the profile page.

## Capabilities

### New Capabilities

- `features/profile` provides the private account profile page.

### Modified Capabilities

- `features/posts` adds a link to the profile from the posts list.

## Impact

The existing account schema and browser session contract cover the new page. The change requires no migration or new third-party dependency.
