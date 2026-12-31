# Deploy on Railway

The repo is ready for Railway:

- `Dockerfile` binds to `$PORT` (Railway injects it) and defaults to 8000.
- `railway.json` sets the Dockerfile builder, `/api/ready` healthcheck and a
  single replica with restart-on-failure.
- `DATA_DIR=/data` is baked into the image. Business state should use
  `DATABASE_URL`; a volume is optional for disposable cache/token compatibility
  but is not a PostgreSQL substitute.

## 1. Put the code on GitHub

The connected checkout already has a Git remote; verify it before deployment:

```bash
git remote -v
git status --short --branch
```

Do not push a new destination or deploy production from an unreviewed branch.
Use an explicitly approved staging service and branch.

## 2. Create the service

GitHub path: Railway → New Project → Deploy from GitHub repo → select the repo.
Railway reads `railway.json` and builds the Dockerfile.

CLI path:

```bash
npm i -g @railway/cli
railway login
railway init
railway up
```

## 3. Add PostgreSQL and configure persistence

Provision a separate disposable/staging PostgreSQL database. Set
`DATABASE_URL` through Railway Variables and never set it to a production-like
database. Optional `/data` volume storage is not the source of truth for
business records.

## 4. Variables

| Variable | Value |
| --- | --- |
| `PROVIDER` | `dual` (or `unified_login`) |
| `IG_UNIFIED_APP_ID` | Meta app id |
| `IG_UNIFIED_APP_SECRET` | Meta app secret |
| `IG_UNIFIED_CONFIG_ID` | Unified Login configuration id |
| `IG_UNIFIED_ACCESS_TOKEN` | current system user token, or leave empty and use OAuth |
| `IG_UNIFIED_REDIRECT_URI` | `https://<railway-domain>/auth/callback` |
| `BASE_URL` | `https://instastorygo.com` |
| `ADSENSE_CLIENT` | AdSense publisher ID (`ca-pub-` plus 16 digits); optional until AdSense is enabled |
| `ADSENSE_PUBLISHER_ID` | Preferred publisher ID (`pub-` or `ca-pub-` plus 16 digits); drives `/ads.txt` |
| `ADSENSE_ADS_TXT` | Optional complete `ads.txt` contents for additional authorized sellers |
| `OAUTH_SETUP_KEY` | random string, 32+ characters |
| `DATA_DIR` | `/data` (already in the image) |
| `DATABASE_URL` | Approved staging PostgreSQL URL from Railway Variables |
| `IG_ACCESS_TOKEN` | optional, Business Discovery |
| `IG_BUSINESS_ACCOUNT_ID` | optional, Business Discovery |

Never commit `.env`; `.dockerignore` excludes it. Set secrets in Railway's
Variables tab, which encrypts them at rest.

## 5. Domain

Settings → Networking → **Generate Domain** if a Railway domain is needed. The
public site uses `https://instastorygo.com`; set `BASE_URL` to that value and
set `IG_UNIFIED_REDIRECT_URI` to the chosen public domain's `/auth/callback`,
then redeploy so canonical URLs, sitemap and OAuth redirects match.

## 6. Meta configuration (your action)

In Meta App Dashboard → the Unified Login configuration → Redirect URLs, add
exactly:

```
https://<railway-domain>/auth/callback
```

Meta requires an exact match, including scheme and trailing path. This changes
production credentials, so it stays with you.

## 7. Verify

```bash
curl https://<railway-domain>/api/ready
# {"ok":true,"database":"available"}

curl -I https://<railway-domain>/en/          # 200, gzip
curl https://<railway-domain>/sitemap.xml     # absolute Railway URLs
```

Then open `https://<railway-domain>/krishnaram69rk/`. To re-authorise, use
`/auth/start?key=<OAUTH_SETUP_KEY>`.

## 8. Operations

- **One replica only until shared persistence and process-local operational
  state are approved.** Set `numReplicas` to 1, which `railway.json` already does.
- **Backups.** Use provider-managed PostgreSQL backups/PITR and the repository's
  redacted backup/restore procedures. Do not treat `/data/*.db` files as the
  authoritative staging or production recovery source.
- **Logs.** Everything goes to stdout. Tokens are never logged.
- **Healthcheck.** `/api/ready` requires database and migration readiness.

## 9. Cost estimate

| Item | Estimate |
| --- | --- |
| Hobby plan | $5/month, includes usage credit |
| Small service (1 vCPU burst, ~512 MB) | typically within the credit |
| Volume | ~$0.25/GB-month |
| Egress | small at this traffic level |
| **Typical total** | **$5–10/month** |

Estimates, not a quote. Nothing has been purchased.

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| 502 from Railway edge | container not listening on `$PORT`; rebuild from this Dockerfile |
| `unable to open database file` | volume missing or not mounted at `/data` |
| `redirect_uri` mismatch on login | `IG_UNIFIED_REDIRECT_URI` differs from the Meta configuration |
| Data resets after deploy | no volume mounted |
| Sitemap has localhost URLs | Production `BASE_URL` is set to a local address |
