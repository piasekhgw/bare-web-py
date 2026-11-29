# capabilities/ui Specification

## Purpose

Shared look of every page: the HTML document layout, the not-found page and wireframe components rendered with htpy; extra keyword arguments become HTML attributes and `class_` is appended to a component's own classes.

## Requirements

### Requirement: Layout
`APP_NAME` SHALL be the configured application name as a string. `layout(title=...)[children]` SHALL render an HTML5 document titled `<title> · <APP_NAME>` that links `/static/app.css`, loads htmx and its SSE extension from the jsDelivr CDN pinned to exact versions with Subresource Integrity, boosts navigation in its main element and contains no inline scripts or styles.

#### Scenario: Document shell
- **WHEN** the layout is rendered with a title and children
- **THEN** the document starts with `<!doctype html>`, has the title, the stylesheet, `hx-boost="true"` and the children

#### Scenario: Pinned scripts
- **WHEN** the layout is rendered
- **THEN** each of its two scripts is loaded from an exact CDN version with a sha384 integrity and `crossorigin="anonymous"`

### Requirement: Not-found page
`not_found_page()` SHALL render the layout with a "404 — Not found" card and a link back to `/`.

#### Scenario: Not-found content
- **WHEN** the not-found page is rendered
- **THEN** it says 404 and links to `/`

### Requirement: Button
`button(variant="primary"|"secondary", type="button", class_="", **attrs)[children]` SHALL render a `<button>` of the given type and variant with the extra attributes.

#### Scenario: Defaults and attributes
- **WHEN** a button is rendered with `hx_post` and `class_`
- **THEN** it is a primary `type="button"` button with `hx-post` and the extra class

#### Scenario: Secondary submit
- **WHEN** a button is rendered with `variant="secondary"` and `type="submit"`
- **THEN** it is a secondary submit button

### Requirement: Badge
`badge(variant="default"|"solid"|"muted")[children]` SHALL render an inline label in the variant's style.

#### Scenario: Variants
- **WHEN** a badge of each variant is rendered
- **THEN** each has its variant's classes

### Requirement: Card
`card(title=None)[children]` SHALL render a bordered `<section>` with an `<h2>` title only when a title is given.

#### Scenario: With and without a title
- **WHEN** a card is rendered with and without a title
- **THEN** only the first has an `<h2>` heading

### Requirement: Input field
`input_field(name=..., label=..., type="text", id=None)` SHALL render a `<label>` bound to an `<input>` whose id is the given one or `input-<name>` with characters other than letters, digits, `_` and `-` replaced by `-`.

#### Scenario: Derived id
- **WHEN** an input field is rendered for `user[email]` without an id
- **THEN** the label and the input share the id `input-user-email-`

#### Scenario: Given id
- **WHEN** an input field is rendered with `id="email"`
- **THEN** the label and the input use `email`

### Requirement: Modal
`modal(id=..., title=...)[children]` SHALL render a native `<dialog>` driven by the Popover API, labelled by its title, with a close button.

#### Scenario: Popover dialog
- **WHEN** a modal is rendered
- **THEN** it is a popover `<dialog>` labelled by its title with a button that hides it

### Requirement: Escaping
Components SHALL HTML-escape text content and attribute values.

#### Scenario: Script text is escaped
- **WHEN** a card title contains `<script>`
- **THEN** the output contains `&lt;script&gt;` and no `<script>` element
