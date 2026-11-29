## 1. Capability contracts

- [ ] 1.1 Add the database models and migration, with real PostgreSQL tests for upgrades, constraints, and preservation of the existing schema.
- [ ] 1.2 Implement and test credential issuance, validation, expiry, and revocation after the database contract passes.

## 2. Browser features

- [ ] 2.1 Implement and test registration, sign-in, sign-out, and password recovery, including throttling, mail failure, reset concurrency, and the browser session state after successful and failed resets.
- [ ] 2.2 Implement and test the private list and create, edit, and delete forms, including validation, ownership boundaries, and escaped rendering.
- [ ] 2.3 Replace the home showcase with navigation and update its scenario evidence.
- [ ] 2.4 Verify that the development email contains a usable reset link and that access logs, application diagnostics, and page titles omit the raw token.

## 3. Verification

- [ ] 3.1 Verify the registered routes and whole-application checks through the bare-web-py scheduler, then archive and promote the verified graph through finalization.
