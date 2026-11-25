## ADDED Requirements

### Requirement: Greeting text
`greeting(name)` SHALL return `Hello, <name>!` and SHALL use `Hello, visitor!` for a blank name.

#### Scenario: Named visitor
- **WHEN** `greeting("Ada")` is called
- **THEN** it returns `Hello, Ada!`

#### Scenario: Blank name
- **WHEN** `greeting("  ")` is called
- **THEN** it returns `Hello, visitor!`
