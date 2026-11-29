## MODIFIED Requirements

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
