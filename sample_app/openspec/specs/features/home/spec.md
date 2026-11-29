# features/home Specification

## Purpose

The landing page at `/`, which shows the application name and showcases the shared ui components.

## Requirements

### Requirement: Home navigation

The feature SHALL export its `APIRouter` named `router` from its routes package. `GET /` SHALL respond 200 with an HTML page in the shared layout showing the application name and links to `/register`, `/login`, and `/posts`.

#### Scenario: Home provides entry points
- **WHEN** a visitor requests `/`
- **THEN** the page displays the application name and links to register, sign in, and view posts
