## ADDED Requirements

### Requirement: About page
`GET /about` SHALL answer 200 with an HTML page in the shared layout that greets the visitor.

#### Scenario: Greeting
- **WHEN** a visitor requests `/about`
- **THEN** the answer is a 200 HTML page containing `Hello, visitor!`
