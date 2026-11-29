# features/home Specification

## Purpose

The landing page at `/`, which shows the application name and showcases the shared ui components.

## Requirements

### Requirement: Home page
`GET /` SHALL answer 200 with an HTML page in the shared layout that shows the application name and an example of every ui component (buttons, badges, a form with an input field and a modal).

#### Scenario: Showcase
- **WHEN** a visitor requests `/`
- **THEN** the answer is a 200 HTML page with the application name, buttons, badges, a search input and a popover dialog
