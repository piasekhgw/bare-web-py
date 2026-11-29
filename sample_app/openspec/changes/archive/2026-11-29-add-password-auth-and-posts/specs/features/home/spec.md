## ADDED Requirements

### Requirement: Home navigation

The feature SHALL export its `APIRouter` named `router` from its routes package. `GET /` SHALL respond 200 with an HTML page in the shared layout showing the application name and links to `/register`, `/login`, and `/posts`.

#### Scenario: Home provides entry points
- **WHEN** a visitor requests `/`
- **THEN** the page displays the application name and links to register, sign in, and view posts

## REMOVED Requirements

### Requirement: Home page

**Reason**: The landing page now provides access to the account and post workflows.

**Migration**: Use the links on the landing page to open those workflows.
