# Test Execution Report

## Project
- Repository: mwkrishnaa5/instaplus5
- Branch: postgres-readiness-review
- Base: main
- Test command: python -m unittest discover -s tests -q

## Latest completed test run

- Passed: 350
- Skipped: 29
- Failed: 0
- Duration: 22.68 seconds

## Additional verification

- `python -m ruff check app tests scripts`: passed.
- `python -m compileall -q app tests scripts`: passed.
- `npm ci`: passed.
- `npx playwright install chromium`: passed.
- `npx playwright install-deps chromium`: passed.
- `npm run test:e2e`: 3 Chromium smoke tests passed.
- Docker: `docker build -t instaplus5:review .` passed.
- Container: `/api/live` and `/api/ready` both returned HTTP 200.
- Disposable PostgreSQL 17.12:
  fresh install migrated 12 components;
  repeat apply returned no pending migrations;
  existing account-v1 row upgrade preserved data;
  custom-format dump was validated and restored into empty and encrypted-restore targets;
  restored targets had 38 tables, 21 migration rows and zero unvalidated constraints.
- Representative legacy SQLite import rehearsal passed for account, marketplace,
  billing, social, Instagram, Unified Login and token records. Duplicate retry
  and conflict rollback were verified.
- Frontend build script: not configured; no production build command is available.

## Warning
StarletteDeprecationWarning:
Using httpx with starlette.testclient is deprecated.
The warning recommends installing httpx2.

## Important limitations
- The 29 skipped tests include live/provider checks and any PostgreSQL tests without an explicit disposable target.
- Managed/remote PostgreSQL and Render production migration are not verified.
- Real Meta and Razorpay live transactions are not performed.
- Real SMTP delivery is not performed.
- Managed external backup storage and production restore ownership are not verified.
- Passing tests do not establish staging or production readiness.

## Conclusion
The integrated branch reported 350 backend tests executed, 29 skipped,
0 failed, plus 3 passing Chromium smoke tests.
The explicit loopback disposable PostgreSQL 17.12 suite reported 36 tests passed.
