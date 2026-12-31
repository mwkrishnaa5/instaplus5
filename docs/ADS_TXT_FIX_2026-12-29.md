# AdSense ads.txt routing fix

## Summary

- Added environment-derived publisher configuration using
  `ADSENSE_PUBLISHER_ID`.
- Preserved legacy `ADSENSE_CLIENT` compatibility.
- Removed the hardcoded publisher ID from the ads.txt response.
- Kept `/ads.txt` and `/ads.txt/` ahead of the Instagram catch-all route.
- Returned `text/plain; charset=utf-8`.
- Returned HTTP 503 with a clear configuration message when the publisher ID
  is missing or invalid.

## Publisher format

When `ADSENSE_PUBLISHER_ID` is valid in `pub-` or `ca-pub-` form, `/ads.txt`
returns:

```text
google.com, pub-<16 digits>, DIRECT, f08c47fec0942fa0
```

Optional `ADSENSE_ADS_TXT` content is appended after this canonical record.

## Changed files

- `app/config.py`
- `app/main.py`
- `tests/test_app.py`
- `tests/test_config.py`
- `.env.example`
- `render.yaml`
- `README.md`
- `docs/DEPLOY_RENDER.md`
- `docs/DEPLOY_RAILWAY.md`

## Test results

- Focused ads.txt/profile/config tests: passed.
- Backend suite: 323 tests passed, 26 skipped.
- Playwright: 2 browser smoke tests passed.
- Ruff: passed.
- Docker production build: passed.
- Docker configured-publisher smoke:
  - `/ads.txt`: HTTP 200
  - `/ads.txt/`: HTTP 200
  - Content-Type: `text/plain; charset=utf-8`
- Docker missing-publisher smoke:
  - `/ads.txt`: HTTP 503
  - Plain-text missing configuration message.

## Production verification

`https://instastorygo.com/ads.txt` was checked without deployment or account
changes:

- It redirects to `/ads.txt/`.
- The live deployed `/ads.txt/` currently returns HTTP 403 and HTML.
- This result is from the existing deployed service and does not change until
  the repository is deployed.

No production service, repository connection, domain, or environment variable
was changed.

## Manual Render configuration

`ADSENSE_PUBLISHER_ID` must be added manually in the Render environment
after the real AdSense publisher ID is known. Do not set a placeholder or
invented ID. The existing Render blueprint now declares this variable with
`sync: false`.
