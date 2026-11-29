# features/posts Specification

## Purpose

TBD - created by archiving change add-password-auth-and-posts. Update Purpose after archive.

## Requirements

### Requirement: Post pages are private

The feature SHALL export its `APIRouter` named `router` from its routes package and require a current account on every route. A request without a current account SHALL receive a 303 redirect to `/login` before checking the submission format, CSRF, or any post data.

#### Scenario: Signed-out visitors cannot use posts
- **WHEN** a visitor without a valid session requests any post route
- **THEN** it redirects to sign-in without reading or modifying post data

### Requirement: Post submission media type and CSRF

Post creation, editing, and deletion forms SHALL submit `application/x-www-form-urlencoded`. For a signed-in request, the route SHALL check the media type before CSRF. It SHALL return 415 for an unsupported media type, including `multipart/form-data`. On supported submissions it SHALL verify CSRF before looking up posts or validating content.

#### Scenario: Unsupported submission formats leave posts unchanged
- **WHEN** a signed-in user submits a create, edit, or delete request as multipart or another unsupported media type
- **THEN** the response is 415 regardless of the presence of a CSRF token
- **AND** no post is created, updated, or deleted

#### Scenario: Post writes require CSRF
- **WHEN** a signed-in user submits a URL-encoded post mutation with missing or invalid CSRF
- **THEN** it returns 403 without modifying posts

### Requirement: Post lookup and ownership

All reads and mutations of an existing post SHALL be scoped by both the requested post ID and the authenticated owner in the database operation. A missing, malformed, or another user's ID SHALL produce the same 404 for a signed-in request. On a POST with a supported media type and valid CSRF, the 404 SHALL take precedence over submitted post field errors.

#### Scenario: A guessed ID gives no access to another owner's post
- **WHEN** a user requests an edit form, submits an edit, or attempts deletion using another user's ID
- **THEN** the response is the same 404 as for a missing or malformed ID
- **AND** the other user's post is unchanged and undisclosed

#### Scenario: Post lookup takes precedence over field validation
- **WHEN** a signed-in user submits a URL-encoded edit or delete request with valid CSRF, a malformed, nonexistent, or other-owner ID, and missing or invalid post fields
- **THEN** the response is the same 404 for each ID and no post is changed

### Requirement: Private HTML responses

Successful pages and validation responses SHALL use the shared HTML layout, send `Cache-Control: no-store`, opt out of HTMX boosting and history caching, and render user content as escaped plain text.

#### Scenario: Post forms and list are private HTML
- **WHEN** a signed-in user loads a post page or gets a validation response
- **THEN** the page uses the shared layout, prevents HTTP and HTMX history caching, and escapes user content

### Requirement: List own posts

`GET /posts` SHALL return 200 and display all posts owned by the signed-in account with title and body, newest first by `created_at DESC, id DESC`. The page SHALL also show an empty state when appropriate, a link to create a post, the respective edit and delete controls, and a CSRF-protected sign-out form. The page SHALL provide a `Profile` link to `/profile` with and without posts, using full-page navigation.

#### Scenario: The list contains only the owner's posts
- **WHEN** an account opens the list while both it and another account have posts
- **THEN** it sees only its own titles and bodies in the defined order, with content containing HTML syntax visibly escaped

#### Scenario: An empty list offers creation
- **WHEN** an account without any posts visits the list
- **THEN** it sees an empty state and a link to the creation form

#### Scenario: The posts list offers profile navigation
- **WHEN** a signed-in user loads `/posts` with or without posts
- **THEN** it shows a `Profile` link to `/profile` that opens a full page alongside the create and sign-out controls

### Requirement: Create and edit a post

`GET /posts/new` SHALL return a blank form. `GET /posts/{post_id}/edit` SHALL return the owner's existing title and body in the edit form. `POST /posts` SHALL create a post assigned to the authenticated account. `POST /posts/{post_id}/edit` SHALL update the referenced owned post and preserve its owner and creation time.

#### Scenario: An owner creates and edits a post
- **WHEN** a signed-in user submits a valid new post, opens its own edit form and submits valid changes
- **THEN** the forms redirect to the list after the writes, the edit form shows the stored content, and the updated post keeps its ID, owner, and creation time

#### Scenario: A concurrent deletion wins before edit
- **WHEN** the scoped row disappears before the edit mutation
- **THEN** the edit returns 404

### Requirement: Validate post submissions

Both create and edit POST routes SHALL require one `title` and one `body` field, trim surrounding whitespace, and validate the submitted values. Titles SHALL contain 1–200 characters and bodies 1–10,000 characters. NUL characters are invalid. Invalid fields SHALL return an HTML 422 response with field errors. The routes SHALL disregard client-supplied ownership or identifier fields and commit valid mutations before redirecting with 303 to `/posts`.

#### Scenario: Invalid post content is rejected
- **WHEN** a user submits missing, repeated, blank, oversized, or NUL-containing title or body values
- **THEN** the response is a 422 form with field errors and the database is unchanged

#### Scenario: Editing enforces the submitted title length
- **WHEN** the owner submits a URL-encoded edit with valid CSRF, a valid body, and a submitted title that exceeds 200 characters after trimming, including when the only difference from the stored title is an extra character in a line ending
- **THEN** the response is an HTML 422 form with a title field error and leaves the stored title and body intact

#### Scenario: A submitted owner field cannot transfer ownership
- **WHEN** a creation or edit form carries another account ID in an extra ownership field
- **THEN** the authenticated account remains the owner

### Requirement: Delete a post

`POST /posts/{post_id}/delete` SHALL permanently remove the matching owned post and respond 303 to `/posts` only after commit. A repeated deletion or a deletion that loses a concurrent race SHALL return 404.

#### Scenario: An owner deletes a post
- **WHEN** the owner submits the post's CSRF-protected delete form
- **THEN** the response redirects to the list, the deleted post is absent, and a repeated deletion returns 404
