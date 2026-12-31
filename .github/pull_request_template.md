## What changes, and why

## How it was checked

- [ ] Backend: `ruff check .`, `mypy app` and `pytest` pass
- [ ] Frontend: `npm run lint`, `npm run typecheck` and `npm test` pass
- [ ] `npm run e2e` passes, if the interface or the API changed
- [ ] New behaviour has a test; a fixed bug has a test that failed before
- [ ] A calculation is checked against a value worked out independently
- [ ] A database change comes with a migration, an API change with new types (`npm run gen:api`)
- [ ] No secrets, personal data or real datasets in the code, tests, logs or screenshots
