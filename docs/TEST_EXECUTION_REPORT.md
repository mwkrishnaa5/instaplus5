# Test Execution Report

## Project
- Repository: mwkrishnaa5/instaplus5
- Branch: integrate/pr1-pr2-main
- Integration commits: PR #1 and PR #2 merge commits
- Test command: python -m unittest discover -s tests -q

## Latest completed test run

- Passed: 345
- Skipped: 26
- Failed: 0
- Duration: 26.70 seconds

## Additional verification

- `python -m ruff check app tests scripts`: passed.
- `python -m compileall -q app tests scripts`: passed.
- `npm ci`: passed.
- `npx playwright install chromium`: passed.
- `npx playwright install-deps chromium`: passed.
- `npm run test:e2e`: 3 Chromium smoke tests passed.
- Docker: `docker build -t instaplus5:review .` passed.
- Container: `/api/live` and `/api/ready` both returned HTTP 200.
- Frontend build script: not configured; no production build command is available.

## Warning
StarletteDeprecationWarning:
Using httpx with starlette.testclient is deprecated.
The warning recommends installing httpx2.

## Important limitations
- The 26 skipped tests include optional PostgreSQL/live/provider checks.
- PostgreSQL integration against a managed production or disposable database is not confirmed.
- Real Meta and Razorpay live transactions are not performed.
- Real SMTP delivery is not performed.
- Real encrypted backup restore drill is not performed against external infrastructure.
- Passing tests do not establish staging or production readiness.

## Conclusion
The integrated branch reported 345 backend tests passed, 26 skipped,
0 failed, plus 3 passing Chromium smoke tests.
