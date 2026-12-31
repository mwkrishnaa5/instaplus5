# InstaStoryGo next implementation roadmap

**Prepared:** 2026-12-29  
**Basis:** [`CURRENT_STATE_AUDIT_2026-12-29.md`](./CURRENT_STATE_AUDIT_2026-12-29.md)

This roadmap is based on current source, tests, and existing product/operations
documents. “Implemented” does not mean live-verified. Product semantics that
are not present in the repository are explicitly marked as decisions, not
assumptions. Work against production data, credentials, or payment flows
requires the relevant operator approval.

## Priorities at a glance

| Priority | Task IDs | Focus |
|---|---|---|
| **P0 — Critical** | P0-01, P0-02, P0-03 | Production data safety; replay-safe billing; enforce configured entitlements. |
| **P1 — High** | P1-01, P1-02, P1-03, P1-04 | Matching correctness; admin bootstrap; provider certification; truthful operating docs. |
| **P2 — Medium** | P2-01, P2-02 | Account recovery decision/implementation; complete CSRF coverage. |
| **P3 — Later** | P3-01 | Browser-level regression coverage; only pursue product expansions after approval. |

---

## P0 — Critical

### P0-01 — Establish production database and recovery readiness

- **Feature/module:** Production operations, database, deployment.
- **Current status:** **Blocked / unverified.** Production configuration and
  data location were not inspected. Source requires PostgreSQL in production;
  At the original baseline, `render.yaml` did not provision it and described
  `DATABASE_URL` as optional. It now requires an operator-provided PostgreSQL
  URL and still does not provision the database resource.
- **Problem or missing requirement:** A Render deployment without a valid
  PostgreSQL URL fails during store initialization. The blueprint points
  `DATA_DIR` at ephemeral `/tmp/data`; the current deploy guide still suggests
  SQLite/environment-token workarounds. The existence, owner, backup, and
  recoverability of any live DB are unknown.
- **Proposed implementation:** First perform an approved, read-only inventory
  of the deployed environment and data owner. Select/provision managed
  PostgreSQL, supply the URL through the host's secret mechanism, run the
  existing backup/restore and migration procedures against a disposable target,
  reconcile data, then request explicit cutover approval. Make the Render
  blueprint/docs require the supported database configuration and remove
  contradictory SQLite claims. Do not migrate, overwrite, or delete production
  data without approval.
- **Exact files likely to change:** `render.yaml`,
  `docs/DB_READINESS.md`, `docs/DEPLOY_RENDER.md`; potentially
  `app/db.py` only if a verified configuration defect needs a source fix.
  Existing operational tools: `scripts/db_backup.py`,
  `scripts/db_restore_drill.py`, `scripts/db_migrate.py`, `scripts/db_import.py`.
- **Database/API changes required:** Provision PostgreSQL and perform a
  controlled, reconciled data migration if needed; no new API endpoint or
  schema is presumed.
- **Dependencies:** Production owner approval; verified target and access;
  preserved token-encryption key; immutable source backup; disposable target;
  operator-approved maintenance/cutover and rollback plan.
- **Acceptance criteria:** Application readiness succeeds against the
  intended PostgreSQL DB; all application store migrations are current;
  a deploy/restart preserves authorized test data; encrypted backup is
  integrity-checked and a restore drill passes on an isolated target; source
  and target counts/relationships reconcile; rollback/cutover ownership is
  recorded without exposing connection strings or records.
- **Required tests:** Existing DB migration, importer, backup, restore-drill,
  PostgreSQL safety/integration tests; deployment `/api/ready` and
  persistence smoke test against an approved non-production target.
- **Risk level:** **Critical** — data loss or unavailable service.
- **Priority:** **P0**.

### P0-02 — Make Razorpay webhook processing replay-safe

- **Feature/module:** Subscription/order billing, webhook persistence.
- **Current status:** **Partially implemented; failure path defective.** HMAC
  verification and duplicate-event detection exist and success replays are
  tested. The event claim is committed before the corresponding business
  update.
- **Problem or missing requirement:** If a transient error occurs after
  `claim_event()` but before the order/mandate/subscription side effects finish,
  the provider's retry is treated as a completed duplicate. The event table
  has no processing/completion state, so an update can be lost permanently.
- **Proposed implementation:** Give event processing durable lifecycle state
  and safe retry semantics. Apply each event's financial/subscription effects
  idempotently; mark completion only after all required effects commit. Ensure
  concurrent deliveries cannot apply effects twice. Keep malformed/unknown
  events observable and avoid turning failures into success-shaped responses.
- **Exact files likely to change:** `app/billing.py`, `app/webapp.py`,
  `tests/test_mandates.py`, `tests/test_payments_http.py`, and a migration test
  if the event table changes.
- **Database/API changes required:** Likely an additive migration for event
  processing state/error/completion fields or an equivalent durable queue
  design. Razorpay's webhook payload and response contract must remain
  compatible.
- **Dependencies:** P0-01 before production rollout; confirm event retention
  and retry policy; no live payment tests without operator approval.
- **Acceptance criteria:** Successful delivery updates state once; duplicate
  and concurrent delivery do not duplicate money, notifications, or access;
  injected failure after claim is retried and eventually applies the event;
  malformed payloads do not get permanently marked complete; a completed
  event replay is safely acknowledged.
- **Required tests:** Route/store tests for signature rejection, order and
  mandate events, duplicate success, concurrent duplicate, injected DB failure
  after claim, retry after failure, malformed signed payload, and migration of
  existing event records.
- **Risk level:** **High** — incorrect paid access or missed billing state.
- **Priority:** **P0**.

### P0-03 — Enforce the configured plan limits at server-side operations

- **Feature/module:** Billing entitlements; campaign, Instagram, and export
  routes.
- **Current status:** **Partial.** Daily AI question usage is enforced.
  Plan definitions also advertise campaign, connected Instagram account, and
  export limits, but corresponding routes do not call the quota mechanism.
- **Problem or missing requirement:** Users can exceed limits shown in pricing;
  client-side hiding alone would not protect these operations. The repository
  does not specify whether campaign caps mean lifetime, monthly, or active
  campaigns, or how account caps treat disconnected/revoked accounts.
- **Proposed implementation:** Before coding, approve the accounting semantics
  for each configured limit. Add atomic server-side checks/consumption to
  campaign creation, account connection, and analytics export. Return a
  consistent upgrade/limit response and show the same limit and usage to the
  user. Preserve AI's existing daily limit.
- **Exact files likely to change:** `app/billing.py`, `app/webapp.py`,
  `app/social.py` if account counting belongs there,
  `app/templates/campaign_form.html`, `app/templates/instagram.html`,
  `app/templates/analytics.html`, `app/templates/subscription.html`, and
  focused tests in `tests/test_mandates.py` or existing workspace/billing test
  files.
- **Database/API changes required:** No external API required. A migration is
  needed only if approved quota semantics require new period/usage records;
  existing `usage_counters` must remain atomic under concurrent requests.
- **Dependencies:** Product owner approves quota units/windows and whether
  deleted/revoked entities count; P0-01 before production deployment.
- **Acceptance criteria:** Every value presented as a limit is enforced in
  server routes; just-below/at/over-limit behavior is deterministic; concurrent
  requests cannot exceed the limit; current usage/reset information matches
  enforcement; free and paid plan changes/expiry use the effective entitlement.
- **Required tests:** Per-feature free/paid/expired plan cases, boundary and
  concurrency tests, revocation/deletion cases for Instagram account caps,
  CSV export denial, campaign creation denial, and unchanged AI quota tests.
- **Risk level:** **High** — entitlement bypass and revenue/trust impact.
- **Priority:** **P0**.

---

## P1 — High

### P1-01 — Correct matching inputs and AI match tenant lookup

- **Feature/module:** `app/matching.py`, `app/ai.py`, `app/market.py`.
- **Current status:** **Implemented with confirmed scoring defects.**
- **Problem or missing requirement:** Budget scoring reads `amount_cents` from
  collaboration history that supplies `agreed_cents`; AI `Tools.matches()`
  treats a brand-profile ID as a user ID. These make the budget factor
  ineffective and can omit matches in AI answers.
- **Proposed implementation:** Use the persisted agreement/payment field that
  represents the intended “typical past fee” (verify product meaning) and look
  up the brand with the identifier type actually passed to the tool. Keep
  scoring explainable and make missing history explicit.
- **Exact files likely to change:** `app/matching.py`, `app/ai.py`,
  optionally `app/market.py`, `tests/test_intelligence.py`,
  `tests/test_conversations_llm.py`.
- **Database/API changes required:** None expected; no public API shape change
  required.
- **Dependencies:** Confirm whether budget scoring should use agreed fee,
  paid amount, or another documented value.
- **Acceptance criteria:** A matching creator with a known affordable
  historical fee receives the correct budget factor; no history remains
  unknown rather than zero-cost; AI matches use the requesting brand profile;
  tenant boundaries remain intact.
- **Required tests:** Scoring with/without historical fee, agreement vs
  recorded payment semantics, AI match for brand IDs differing from user IDs,
  and cross-tenant access regression.
- **Risk level:** **Medium** — misleading recommendations.
- **Priority:** **P1**.

### P1-02 — Add a safe, documented first-admin provisioning path

- **Feature/module:** Accounts and operations.
- **Current status:** **Incomplete.** Admin role and protected admin routes
  exist; public signup excludes admin and no supported bootstrap operation was
  found.
- **Problem or missing requirement:** The console's refund, job, and operations
  functions may be unreachable on a fresh install unless an operator manually
  edits the database.
- **Proposed implementation:** Add a non-public operator CLI/bootstrap that
  uses the existing password hashing/account code, refuses to create another
  initial admin once one exists, avoids logging passwords, and documents
  credential rotation/recovery. Do not add a public admin signup endpoint.
- **Exact files likely to change:** `app/accounts.py` only if a narrowly
  scoped helper is required; new `scripts/create_admin.py`; focused auth tests;
  `README.md` or an operator runbook.
- **Database/API changes required:** No schema/API change expected.
- **Dependencies:** Define operator authorization and deployment invocation.
- **Acceptance criteria:** An authorized operator can provision the first
  admin; repeat/bootstrap attempts fail safely; no public route can self-assign
  admin; password and session handling reuse current secure primitives.
- **Required tests:** Script tests for first creation, duplicate prevention,
  invalid input, no password output, and denial of role escalation through
  signup.
- **Risk level:** **High** — privileged account creation.
- **Priority:** **P1**.

### P1-03 — Certify Meta and Razorpay integrations in controlled environments

- **Feature/module:** External OAuth, data sync, checkout, mandates, and
  webhooks.
- **Current status:** **Not live-verified.** Automated mocks/stubs exist;
  this audit did not contact either provider.
- **Problem or missing requirement:** Passing local API-shape tests does not
  prove Meta permissions/App Review, redirect configuration, Razorpay
  signatures/webhook delivery, plan mappings, cancellation, or refunds work
  with provider systems.
- **Proposed implementation:** Run a documented sandbox/staging certification
  after persistent DB setup. Record request/response outcomes without storing
  secrets or personal data. Keep real charges/refunds and production token
  access behind explicit operator approval.
- **Exact files likely to change:** `FEATURE_STATUS.md`,
  `docs/DB_READINESS.md`, `docs/DEPLOY_RENDER.md`, relevant live-gated tests
  under `tests/test_live_*.py`, `tests/test_mandates.py`, and
  `tests/test_payments_http.py` only if certification reveals a defect.
- **Database/API changes required:** Provider credentials/scopes/plan IDs and
  webhook setup; no schema assumed.
- **Dependencies:** Meta App Review/approved permissions and test account;
  Razorpay sandbox keys, webhook secret/URL, mapped plan IDs; P0-01 and P0-02.
- **Acceptance criteria:** OAuth callback and authorized sync succeed for each
  intended flow; unsupported scopes/accounts fail with documented errors;
  sandbox order, mandate, renewal, cancellation, refund, and webhook retry
  flows reconcile with local state; evidence is labelled correctly; no live
  transaction occurs without separate approval.
- **Required tests:** Existing live-gated tests with explicitly provided
  credentials, sandbox payment lifecycle tests, provider webhook signature
  verification, and post-run state reconciliation.
- **Risk level:** **High** — external permissions and financial operations.
- **Priority:** **P1**.

### P1-04 — Reconcile product, architecture, test, and deployment documentation

- **Feature/module:** Product and operations documentation.
- **Current status:** **Out of date / contradictory.**
- **Problem or missing requirement:** Existing files have claims contradicted
  by current source, including conversations, renewal notifications, gateway
  mandates, test repository/results, ads configuration, and production DB
  requirements.
- **Proposed implementation:** Update each existing document from verified
  source/test evidence; distinguish implemented, mock/stub, sandbox, live, and
  operationally unknown. Do not claim production state without evidence.
- **Exact files likely to change:** `FEATURE_STATUS.md`,
  `docs/ARCHITECTURE.md`, `docs/AUDIT.md`, `docs/TEST_EXECUTION_REPORT.md`,
  `README.md`, `docs/DEPLOY_RENDER.md`, `docs/DEPLOY_RAILWAY.md`,
  `render.yaml` comments only if required by P0-01.
- **Database/API changes required:** None.
- **Dependencies:** P0-01 and P1-03 findings for production claims; current
  test run and reviewed source.
- **Acceptance criteria:** Repository/branch/test dates are correct; all
  feature claims link to current implementation or are labelled unknown;
  Render setup matches enforced runtime requirements; ads and matching
  terminology match behavior; no secret values are included.
- **Required tests:** Documentation consistency review and
  `git diff --check`; no application test required for documentation-only
  edits.
- **Risk level:** **Medium** — operator and customer misconfiguration.
- **Priority:** **P1**.

---

## P2 — Medium

### P2-01 — Decide and, if approved, implement account verification and recovery

- **Feature/module:** Account lifecycle, email integration.
- **Current status:** **Not implemented; requirements and provider unspecified.**
- **Problem or missing requirement:** `FEATURE_STATUS.md` lists email
  verification and password reset as absent, but no delivery provider,
  expiration policy, or product requirement is established by the code.
- **Proposed implementation:** Obtain product/security approval for
  verification policy, recovery tokens/expiry, email provider, abuse controls,
  and account-enumeration behavior. Only then add a single-use,
  expiring-token flow with auditable invalidation; do not invent a mail
  provider.
- **Exact files likely to change:** `app/accounts.py`, `app/webapp.py`,
  new migration under the account store, `app/templates/auth.html`, new
  email adapter/configuration, and `tests/test_auth_routes.py`.
- **Database/API changes required:** Likely token-purpose/expiry storage and
  configured email delivery; exact schema depends on approved design.
- **Dependencies:** Written product requirements; selected email provider and
  verified sending domain; secrets supplied only through deployment settings.
- **Acceptance criteria:** Approved users can verify and recover accounts
  using single-use expiring links; invalid/replayed/expired links fail safely;
  responses do not disclose whether an email is registered; passwords/tokens
  never appear in logs.
- **Required tests:** Token expiry/replay, account enumeration, delivery
  failure, CSRF, password replacement, and session invalidation as approved.
- **Risk level:** **High** — identity and account recovery.
- **Priority:** **P2**, gated on requirements approval.

### P2-02 — Apply CSRF validation to logout

- **Feature/module:** Workspace authentication.
- **Current status:** **Small confirmed gap.** Logout invalidates the session
  without calling `_check_csrf`.
- **Problem or missing requirement:** Current behavior disagrees with the
  documented CSRF baseline for state-changing routes.
- **Proposed implementation:** Validate the existing form token before
  deleting the session; preserve current logout behavior for valid forms and
  handle invalid/missing tokens consistently with other protected routes.
- **Exact files likely to change:** `app/webapp.py`,
  `app/templates/app_base.html`, `tests/test_auth_routes.py` or
  `tests/test_security_e2e.py`, `FEATURE_STATUS.md`.
- **Database/API changes required:** None.
- **Dependencies:** None.
- **Acceptance criteria:** Valid CSRF logout clears the session; missing or
  mismatched CSRF does not mutate the session; both logout forms continue to
  submit the token.
- **Required tests:** Valid, absent, and mismatched token cases plus session
  cookie/database assertions.
- **Risk level:** **Low to medium** — unauthorized forced logout, not account
  takeover.
- **Priority:** **P2**.

---

## P3 — Later

### P3-01 — Add focused browser tests for critical client interactions

- **Feature/module:** Public profile gallery and workspace frontend.
- **Current status:** **No dedicated browser/JavaScript suite found.**
- **Problem or missing requirement:** Python route tests do not exercise
  keyboard/touch media navigation, modal focus, responsive table labels,
  client search states, or downloader feedback in a real browser.
- **Proposed implementation:** After choosing a supported browser-test runner,
  add a small set of deterministic browser tests against local fixtures. Do not
  add a framework until dependency/CI ownership is agreed.
- **Exact files likely to change:** New browser-test files and test-runner
  configuration; `.github/workflows/unified-oauth-tests.yml` if CI execution
  is approved; `app/static/js/app.js` or `app/static/js/app-ui.js` only for
  defects revealed by tests.
- **Database/API changes required:** None; use isolated fixture responses.
- **Dependencies:** Select runner and browser installation strategy; keep
  external network access disabled in the suite.
- **Acceptance criteria:** Critical client interactions run deterministically
  in CI; tests do not access production or real Instagram media; failures
  identify the affected UI behavior.
- **Required tests:** At minimum profile gallery navigation/close, search
  success/error, downloader URL rejection, and mobile stacked-table labels.
- **Risk level:** **Low**.
- **Priority:** **P3**.

Annual billing and trained/embedding-based matching are explicitly absent in
some documentation, but no approved requirement or product specification was
found. They are **not implementation commitments** in this roadmap; create
separate tasks only after scope, pricing, model/data governance, and acceptance
criteria are approved.

---

## Implementation sequence

### Sprint 0 — Protect production data and billing state

1. Start **P0-01** as an approved inventory/readiness task. Do not guess which
   production database is authoritative and do not migrate or overwrite it.
2. In parallel, implement **P0-02** against isolated test databases; do not
   deploy it to a live payment path until P0-01 and regression tests pass.
3. Obtain decisions for the quota units/windows in **P0-03**, then implement
   enforcement with atomic boundary tests. P0-01 is required before production
   rollout, not before isolated development.
4. Keep production migrations and payment operations behind explicit approval.

### Sprint 1 — Correct core product decisions and access

1. Complete **P1-01** with tests and confirmed fee semantics.
2. Complete **P1-02** before relying on admin-only operational routes.
3. Run **P1-03** in sandbox/staging only after database and webhook readiness.

### Sprint 2 — Establish one trustworthy product/operations reference

1. Complete **P1-04** from validated Sprint 0/1 evidence.
2. Decide whether email verification/recovery is required; if approved, start
   **P2-01** with the chosen provider and policy.
3. Complete **P2-02** and correct the CSRF documentation statement.

### Sprint 3 — Frontend resilience and future product choices

1. Start **P3-01** once a browser runner and CI ownership are approved.
2. Treat annual billing and trained matching as separate product discovery,
   not implied implementation work.

## Dependencies and “do not start yet” gates

- Do not cut over or migrate production records before source ownership,
  encrypted backups, key custody, target reconciliation, and rollback approval
  are confirmed (P0-01).
- Do not deploy webhook schema/behavior changes to production payment handling
  until the event migration and retry behavior pass isolated tests (P0-02).
- Do not implement campaign/account/export caps until the counting window and
  treatment of active, revoked, deleted, and historical records are specified
  (P0-03).
- Do not create a public admin-signup path; P1-02 must remain operator-only.
- Do not run real charges/refunds or access live Meta user data as part of
  sandbox certification (P1-03) without explicit operator approval.
- Do not reimplement features already present: conversation history, renewal
  reminder notifications, mandate storage/handlers, PostgreSQL migration
  utilities, or the ads route. Correct the documentation and the identified
  defects instead.

## Final recommendation

**Best next implementation task: P0-02 — make Razorpay webhook processing
replay-safe.** It is a confirmed, self-contained data-integrity defect in a
financial workflow; it can be fixed and failure-injection-tested using isolated
stores without production credentials or changes to live data. Production
rollout still depends on P0-01.

### Ready-to-use implementation prompt

> In InstaStoryGo, make Razorpay webhook processing durable and replay-safe.
> First inspect `app/webapp.py`'s `/webhooks/razorpay` handler,
> `app/billing.py`'s `webhook_events` schema and `claim_event`, and the existing
> mandate/payment tests. Preserve signature verification and current event
> behavior. A verified event must not be permanently marked complete before
> its order/mandate/subscription effects commit. Add the smallest safe migration
> or equivalent durable processing design so transient failures can be retried,
> concurrent deliveries cannot apply financial effects twice, and completed
> replays remain idempotent. Validate signed payload structure and avoid
> success-shaped responses for failed processing. Add focused tests for
> successful delivery/replay, concurrent duplicates, injected failure after
> initial claim followed by retry, malformed signed payload, and existing-row
> migration. Run the focused payment/mandate tests, the complete backend suite,
> Ruff, and inspect the complete diff. Do not access production credentials or
> data, run real payments, commit, push, or deploy.
