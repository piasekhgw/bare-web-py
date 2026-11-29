# capabilities/mail Specification

## Purpose

Sends outgoing e-mail (kept in an outbox in tests, printed in development, sent over SMTP in production) and builds the base URL of links in e-mails.

## Requirements

### Requirement: Sending
`await send(to=..., subject=..., body=...)` SHALL deliver one plain-text message from `MAIL_FROM` with the given recipient, subject and body: in `APP_ENV=test` it is appended to the outbox, in development it is printed to stdout and in production it is sent over SMTP with STARTTLS to `SMTP_ADDRESS:SMTP_PORT`, logging in when `SMTP_USERNAME` is set.

#### Scenario: Test outbox
- **WHEN** a message is sent with `APP_ENV=test`
- **THEN** the outbox holds it with the sender, recipient, subject and body

#### Scenario: Development prints
- **WHEN** a message is sent with `APP_ENV=development`
- **THEN** stdout shows the sender, recipient, subject, and decoded plain-text body
- **AND** a URL in the body can be copied verbatim from its line in stdout
- **AND** the outbox and SMTP transport receive no message

#### Scenario: Production SMTP
- **WHEN** a message is sent with `APP_ENV=production`
- **THEN** it is sent over SMTP after STARTTLS, with a login only when `SMTP_USERNAME` is set

#### Scenario: Production without an SMTP server
- **WHEN** a message is sent with `APP_ENV=production` and no `SMTP_ADDRESS`
- **THEN** sending fails with an error naming `SMTP_ADDRESS`

### Requirement: Links
`base_url()` SHALL return the scheme and host of links in e-mails, `https://<APP_DOMAIN>` in production and `http://<APP_DOMAIN>` otherwise; it is never taken from a request.

#### Scenario: Development link
- **WHEN** `APP_ENV` is `development` and `APP_DOMAIN` is `localhost:8000`
- **THEN** `base_url()` is `http://localhost:8000`

#### Scenario: Production link
- **WHEN** `APP_ENV` is `production` and `APP_DOMAIN` is `example.com`
- **THEN** `base_url()` is `https://example.com`

### Requirement: Production settings
`APP_DOMAIN` and `MAIL_FROM` SHALL keep their development defaults outside production only; in production a missing one fails at startup.

#### Scenario: Missing production settings
- **WHEN** `APP_ENV` is `production` and `APP_DOMAIN` or `MAIL_FROM` is not set
- **THEN** reading the settings fails naming the missing variables
