# InstaStoryGo current-state audit

**Audit date:** 2026-12-29  
**Repository:** `mwkrishnaa3/instaplus1`  
**Scope:** Current checked-out worktree, not a claim about the deployed application.

## Executive summary

InstaStoryGo is two applications in one FastAPI service:

1. A public, server-rendered Instagram profile lookup site with provider-backed
   profile/media responses, profile search, and a restricted media download proxy.
2. A role-scoped creator/brand workspace for Instagram data, creator discovery,
   campaigns, collaboration operations, manual payment records, analytics,
   subscriptions, notifications, and an evidence-constrained assistant.

The codebase has substantial implementation and automated coverage. The complete
backend test command passed in this audit (314 tests, 26 skipped); Ruff passed.
Those results are not production certification: no live Meta, Razorpay, LLM,
production database, or deployment was contacted. The skipped tests include
external/live and PostgreSQL-gated cases.

The highest risks are:

- Production persistence is unknown. The Render blueprint has no attached
  PostgreSQL resource and describes `DATABASE_URL` as optional, but the
  application explicitly refuses SQLite and startup without PostgreSQL in a
  production/Render environment. The configured `/tmp/data` is ephemeral.
- Razorpay webhook IDs are committed as claimed before the event's business
  effects run, then later deliveries are treated as processed duplicates. A
  transient failure after that commit can suppress a retry, potentially losing
  a subscription or payment update.
- Plan configuration advertises campaign, connected-account, and export limits,
  but route-level quota consumption is only used for AI questions.
- Matching has two source-level correctness defects: historical collaboration
  fees are read under a field name not returned by the query, and the AI
  assistant looks up a brand by user ID even though its tenant ID is a brand
  profile ID.
- Several key documents materially disagree with the current code, including
  the feature status, architecture, test report, and deployment instructions.

## Scope and evidence boundaries

The audited checkout is branch `fix/meta-unified-workspace-oauth` at
`f154ee9c8e942d38822335f794eebceeb93ef8b4`; the known `origin/main` tip is
`5513bdf1ba78b65ceacf67ab0673c11514f77cdc`. The checkout was already dirty
before this audit: 18 tracked files were modified and `.vscode/` plus
`migration-status.txt` were untracked. Those changes were treated as existing
user work and left untouched. The audit describes the effective worktree where
relevant; it does not claim that every finding is present on `main` or in
production.

Evidence was gathered from the repository documentation, application and
provider modules, templates and static JavaScript, database and domain stores,
tests, deployment files, and the relevant worktree diff. No `.env` values,
production secrets, production records, or live provider responses were
inspected. No production or staging endpoint was contacted.

## Application inventory

### Public application and provider layer

| Area | Modules | Responsibility |
|---|---|---|
| HTTP application | `app/main.py` | FastAPI setup, public pages, profile/search/download APIs, health/readiness endpoints, public OAuth aliases, SEO/legal pages, and profile error responses. |
| Provider contract and routing | `app/providers/base.py`, `registry.py`, `dual.py`, `normalize.py`, `errors.py` | Provider selection, output normalization, composition of supported sources, and distinct user-facing upstream errors. |
| Meta and vendor providers | `app/providers/graph.py`, `unified_login.py`, `instagram_login.py`, `thirdparty.py` | Business Discovery, Unified Login assigned-account lookup, Instagram Login authorizing-account lookup, and the opt-in licensed-vendor adapter. |
| Profile media and synchronization | `app/instagram.py` | Meta OAuth helpers, API requests, profile/media/insight retrieval, and authorized-account sync. |
| Public lookup persistence | `app/store.py`, `app/cache.py`, `app/security.py` | Lookup audit rows, TTL cache, and process-local rate limiting. |
| Settings/localization | `app/config.py`, `app/i18n.py` | Environment configuration and public-site language strings. |

The lookup path uses configured real sources; there is no demo lookup provider.
Unavailable profile fields remain absent rather than being invented. Provider
capabilities are intentionally limited: Business Discovery is for eligible
professional accounts, Stories/Highlights are not supplied for other accounts
by Meta Business Discovery, Unified Login is limited to accounts shared with
the app, and Instagram Login is limited to the authorizing account. The profile
catch-all is `GET /{slug}/`; `/ads.txt` and `/ads.txt/` are explicitly
registered before it and return the fixed publisher declaration in plain text.
Regression coverage is present for the ad route.

### Workspace and domain modules

| Area | Modules | Responsibility |
|---|---|---|
| Account/session | `app/accounts.py` | User records, password hashing, session digests, authentication, and session expiry. |
| Database | `app/db.py` | SQLite development/test connections, PostgreSQL adapter/pool, migration ledger and guards, and production DB requirements. |
| Marketplace | `app/market.py` | Creator/brand profiles, campaigns, applications, collaborations, deliverables, payment records, shortlists, audit entries, and analytics data. |
| Social connection | `app/social.py`, `app/tokens.py` | Owner-scoped social accounts, OAuth state, encrypted tokens, revocation, legacy-token migration, and single-account token storage. |
| Evidence and reports | `app/evidence.py`, `app/insights.py` | Source-labelled metric/media storage, availability tracking, growth/content/audience reports, and recommendations. |
| Discovery | `app/competitors.py`, `app/matching.py` | Business Discovery competitor snapshots and explainable rule-based creator scoring. |
| Assistant | `app/ai.py`, `app/conversations.py` | Tenant-bound evidence tools, deterministic rules answers, optional OpenAI-compatible completion, and persisted conversation history. |
| Billing/payments | `app/billing.py`, `app/payments_gateway.py` | Plans, subscriptions, usage counters, payment orders, Razorpay gateway operations, mandates, event deduplication, and expiry. |
| Operations | `app/jobs.py`, `app/notifications.py` | Persistent queued jobs with retries/deduplication and owner-scoped notifications/reminders. |
| Workspace HTTP | `app/webapp.py` | Signup/login/logout, role-specific workspace pages and mutations, Instagram connection/sync, campaign/payment workflows, AI, notifications, admin, billing, and provider callbacks. |

### Frontend

The app uses Jinja templates in `app/templates/`, one main stylesheet at
`app/static/css/app.css`, and vanilla JavaScript in
`app/static/js/app.js` and `app/static/js/app-ui.js`. The public site and
workspace share the base template; the workspace has role-specific navigation,
responsive data tables, chart rendering, forms, dialogs, and profile media
viewers. The landing page includes an explicitly labelled illustrative
interface preview; it is not a profile provider or source of lookup results.
No dedicated JavaScript/browser test runner is present in the inspected
repository; automated validation is primarily Python-side.

### Scripts and deployment

The `scripts/` directory contains database backup, restore-drill, import and
migration tooling; legacy token migration/checking; lookup-data deletion;
Graph setup; and live verification helpers. Deployment/build evidence includes
`Dockerfile`, `render.yaml`, `railway.json`, and
`.github/workflows/unified-oauth-tests.yml`. The workflow runs the Python
unittest suite on pushes to the named feature branch and pull requests to
`main`; it is not a general browser-test/build pipeline.

## Current feature status

“Verified” below means validated by repository tests or source inspection as
stated; it does not mean production or third-party certification.

| Feature | Current status | Evidence and limits |
|---|---|---|
| Public profile lookup, search, caching, lookup logging, and profile page | Implemented; automated tests pass | Provider behavior is covered with test doubles. Live access remains dependent on Meta/vendor permissions and credentials. |
| Media URL download proxy | Implemented; automated tests pass | Server and client restrict to HTTPS Instagram/Meta CDN hosts. It does not resolve arbitrary Instagram post URLs. |
| Ads declaration route | Implemented; regression-tested | Both supported paths are explicit before the profile catch-all and return plain text. |
| Meta provider variants and OAuth | Implemented; mocked/route-tested | No live OAuth or App Review proof in this audit. Scopes and account assignment constrain access. |
| Workspace authentication and role checks | Implemented; automated tests pass | Signup permits creator/brand roles; no repository-supported admin bootstrap path was found. Email verification and password recovery are absent. |
| Instagram account storage and sync | Implemented; automated tests pass | Tokens are encrypted and sync work can be queued. No real Meta sync was run. |
| Evidence, growth, audience, post, and competitor reporting | Implemented; automated tests pass | Reports preserve source/availability labels; external API access and returned metric coverage are not live-verified. |
| Campaigns, applications, collaborations, deliverables, manual payments | Implemented; automated tests pass | Campaign-to-payment operations are workspace records; campaign payments are not provider escrow/automatic payouts. |
| Rule-based creator matching | Implemented; automated tests pass, but defective scoring paths exist | Matching is fixed-weight and explainable, not a trained/embedding model. Budget-history and AI brand-match defects are described below. |
| Assistant and conversation history | Implemented; automated tests pass | Rules fallback works without an LLM key; live LLM completion was not exercised. Synchronous HTTP/retry waits occur in an async route. |
| Notifications and renewal reminders | Implemented in code | `app/notifications.py` and job/route code provide notifications/reminders; the feature-status document incorrectly says these are absent. No email delivery was found. |
| Subscriptions, one-time payments, mandates, refunds, and webhook handlers | Implemented; mocked/stub-tested | No Razorpay sandbox or live payment was run. Webhook failure/retry handling has a data-integrity gap. |
| Usage quotas | Partially implemented | AI daily questions are consumed in the route. Campaign, connected-account, and export limits appear in plan configuration but are not consumed/enforced by their corresponding routes. |
| PostgreSQL adapter and migration/backup/import utilities | Implemented; deployment status unverified | This audit's test run skipped the PostgreSQL-gated tests. No production database, backup, restore, or cutover was inspected or exercised. |
| Admin console and admin operations | Implemented, provisioning path incomplete | Admin routes exist, but public signup filters admin out and no supported admin-creation CLI/route was found. |
| Annual billing, account verification/recovery, trained matching | Not implemented | Feature-status documentation explicitly lists these as missing; there is no evidence they are approved launch requirements. |

## Confirmed defects and architecture concerns

1. **Production DB configuration mismatch — launch blocker, live state unknown.**
   `app/db.py` refuses SQLite in a production/Render process and requires a
   PostgreSQL `DATABASE_URL`. `render.yaml` declares that value as a
   non-required manual variable, creates no PostgreSQL resource, and uses
   `/tmp/data`. If deployed without a valid PostgreSQL URL, initialization
   fails; if an operator has configured one outside the blueprint, that live
   fact was not checked. The Render guide still describes ephemeral SQLite and
   environment-token workarounds that conflict with current source safeguards.

2. **Webhook replay can suppress a failed event.** In
   `app/webapp.py:razorpay_webhook`, `billing.claim_event()` commits a unique
   event ID before the event is parsed/applied to subscription/order state.
   `claim_event` stores no processing/completion status. If a later DB call or
   notification fails, a provider retry receives “duplicate” and does not
   retry business effects. Existing tests prove a successful duplicate is
   ignored, but do not cover failure after claim.

3. **Published plan limits are not consistently enforced.** `PLANS` defines
   `campaigns`, `instagram_accounts`, and `exports`, while route-level
   `billing.consume()` is only used for `ai_questions_per_day`. The exact
   accounting period/meaning for campaign and account caps is not specified in
   the code, so it must be decided rather than assumed before implementation.

4. **Matching budget input mismatch.** `app/matching.py` reads historical
   `amount_cents`; collaboration rows expose the agreed fee as
   `agreed_cents`. The budget factor therefore receives no past fee from the
   supplied collaboration history and remains “unknown”/zero.

5. **AI match lookup uses the wrong brand identifier.** `webapp._owner()` gives
   the assistant a brand-profile ID. `Tools.matches()` passes it to
   `market.brand_by_user()`, which expects a user ID, so AI match evidence can
   be empty for brands whose IDs do not happen to coincide. The regular
   `/app/matches` route correctly fetches the brand by user ID before matching.

6. **Logout omits the CSRF check.** Signup, login, and most state-changing
   workspace routes use `_check_csrf`; `/logout` deletes the session without
   validating the submitted CSRF token. `FEATURE_STATUS.md` claims CSRF
   coverage for state-changing routes generally.

7. **Admin bootstrap is not exposed as a supported operation.** The account
   store accepts the `admin` role, but public signup only allows `creator` or
   `brand`; no safe operator-only command or setup procedure was found.

8. **Process-local operational state constrains scaling.** The public
   rate-limiter is in-memory and the deployment docs configure one replica.
   This is consistent with a single instance, but limits are not shared across
   multiple instances. The AI route also invokes synchronous `httpx` and
   `time.sleep` retry logic from an async handler, which can block the event
   loop during upstream delays.

## Requirements and documentation gap analysis

### Inconsistencies confirmed in repository files

- `FEATURE_STATUS.md` is dated 2026-12-08 and says conversation history and
  renewal notifications are absent, while current modules/routes implement
  both. It also says CSRF covers all state-changing routes even though logout
  does not check it. Its PostgreSQL/live assertions should not be read as this
  audit's test result.
- `docs/ARCHITECTURE.md` says there is no payment gateway and plan changes only
  record entitlements, despite the current Razorpay order, mandate, webhook,
  cancellation, and refund code.
- `docs/TEST_EXECUTION_REPORT.md` names `minuteway/ok`, an older commit, and
  stale totals rather than this repository and current run.
- `README.md` and `docs/DEPLOY_RAILWAY.md` describe configurable/generated
  `ads.txt` content; current `/ads.txt` returns the fixed publisher declaration.
- `docs/DEPLOY_RENDER.md` describes ephemeral SQLite and environment token
  workarounds; current production DB code rejects SQLite and requires
  PostgreSQL. `render.yaml` has no database resource.
- `docs/DEPLOY_RAILWAY.md` says the repository has no remote and instructs
  pushing `master`; current repository/branch state is different.
- UI/marketing labels “AI matches” in places, while implementation and feature
  documentation identify matching as rule-based fixed-weight scoring. Align
  terminology so “AI” does not imply a trained model.

### Confirmed missing or partially implemented behavior

- Campaign, Instagram-account, and export quotas are configured but not
  server-enforced.
- No email verification or password-reset flow is present; these are listed as
  unimplemented, not established here as approved requirements.
- There is no normal, documented admin provisioning path.
- Provider-dependent paths have automated mocks/stubs but no verified live
  Meta/Razorpay result in this audit.
- No dedicated browser/JavaScript suite was found.
- No automatic campaign payment/escrow/payout integration was found; campaign
  payments are recorded manually. This is stated on the public FAQ and should
  not be represented as automatic marketplace settlement.

## Dependency map and blockers

- **Public lookup:** FastAPI route → provider registry → selected Meta/vendor
  source → normalized profile → cache/lookup audit → Jinja page/JSON response.
  Meta source capabilities require matching account type, token, permissions,
  and (where relevant) App Review.
- **Workspace Instagram intelligence:** authenticated user → creator/brand
  profile ID → OAuth state and social account → encryption key and valid Meta
  OAuth/token → queued or manual sync → jobs worker → evidence/media stores →
  growth, audience, competitor reports, matching, and assistant.
- **Campaign operations:** authenticated brand/creator profile → campaign →
  application decision → collaboration → deliverables and approvals →
  manual payment records and attribution → analytics.
- **Subscription billing:** owner and configured plan → Razorpay keys and
  `RAZORPAY_PLAN_IDS` mapping (for mandates) → provider order/subscription →
  verified webhook/checkout callback → local entitlement → notifications.
  Live safety also depends on webhook URL/configuration and provider approval.
- **All durable workspace features:** database adapter and migrations →
  PostgreSQL URL in production → backup, restore, encryption-key custody, and
  controlled migration/cutover. No production DB or data owner was verified.
- **Admin functions:** existing admin user/session → role-protected admin
  routes; creating the first admin has no repository-supported operator flow.

## Verification run

| Check | Result |
|---|---|
| `/workspaces/instaplus1/.venv/bin/python -m unittest discover -s tests -v` | **314 tests passed; 26 skipped; 0 failures** (18.356 seconds). |
| `/workspaces/instaplus1/.venv/bin/python -m ruff check app tests` | **Passed**. |
| External services / production | Not contacted. No live credentials or records were inspected. |

The unittest output included a Starlette deprecation warning about
`TestClient`/`httpx`; it did not fail the suite. Skips are not evidence of
provider or PostgreSQL readiness.

## Audit changes

No application code, tests, configuration, commits, pushes, or deployments were
changed/performed for the audit. This document and the companion roadmap are
new deliverables; all pre-existing worktree changes listed above were left
untouched.
