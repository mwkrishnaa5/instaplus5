from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.postgres_safety import (
    PostgresTestSafetyError,
    validate_postgres_test_target,
)

PG_URL = os.environ.get("TEST_DATABASE_URL", "")

TABLES = ("metric_snapshots", "media_items", "oauth_tokens", "oauth_states", "social_accounts",
          "subscription_orders", "subscriptions", "usage_counters", "competitor_snapshots",
          "competitor_accounts", "jobs", "payments", "collaborations", "applications",
          "campaigns", "brand_profiles", "creator_profiles", "audit", "sessions", "users",
          "notifications", "conversation_messages", "conversations", "mandates",
          "webhook_events")
TABLES = TABLES + ("lookups", "instagram_login", "unified_login", "db_migrations",
                   "migration_probe")


@unittest.skipUnless(
    PG_URL,
    "PostgreSQL tests require TEST_DATABASE_URL and "
    "ISG_CONFIRM_DISPOSABLE_TEST_DATABASE=1",
)
class PostgresTests(unittest.TestCase):
    def setUp(self):
        self._validate_active_database()

    @classmethod
    def setUpClass(cls):
        test_database_url = validate_postgres_test_target()
        from app.db import _authorize_test_database

        cls._authorize_test_database = _authorize_test_database
        cls._authorize_test_database(test_database_url)
        cls._previous_database_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = test_database_url
        try:
            from app.accounts import AccountStore
            from app.billing import SubscriptionStore
            from app.competitors import CompetitorStore
            from app.conversations import ConversationStore
            from app.db import connect
            from app.evidence import EvidenceStore
            from app.jobs import JobsStore
            from app.market import MarketStore
            from app.notifications import NotificationStore
            from app.social import SocialStore
            from app.store import LookupStore
            from app.tokens import TokenStore

            cls.stores = {
                "accounts": AccountStore,
                "market": MarketStore,
                "evidence": EvidenceStore,
                "social": SocialStore,
                "billing": SubscriptionStore,
                "competitors": CompetitorStore,
                "jobs": JobsStore,
                "notifications": NotificationStore,
                "conversations": ConversationStore,
                "lookups": LookupStore,
                "instagram_login": TokenStore,
                "unified_login": TokenStore,
            }
            cls.tmp = tempfile.TemporaryDirectory()
            cls.conn = connect(Path(cls.tmp.name) / "unused.db")
            for table in TABLES:
                cls.conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
            cls.conn.commit()
            cls.init_stores()
        except BaseException:
            cls._close_stores()
            cls._restore_database_url()
            raise

    @classmethod
    def _validate_active_database(cls):
        test_database_url = validate_postgres_test_target()
        if os.environ.get("DATABASE_URL") != test_database_url:
            raise PostgresTestSafetyError(
                "DATABASE_URL must match the validated TEST_DATABASE_URL."
            )
        return test_database_url

    @classmethod
    def init_stores(cls):
        cls._validate_active_database()
        for name, factory in cls.stores.items():
            old_store = getattr(cls, name, None)
            if old_store is not None:
                old_store._db.close()
            setattr(cls, name, factory(Path(cls.tmp.name) / f"{name}.db"))

    @classmethod
    def tearDownClass(cls):
        cls._close_stores()
        cls._restore_database_url()
        cls.tmp.cleanup()

    @classmethod
    def _close_stores(cls):
        for name in getattr(cls, "stores", {}):
            store = getattr(cls, name, None)
            if store is not None:
                store._db.close()
        connection = getattr(cls, "conn", None)
        if connection is not None:
            connection.close()
        from app.db import close_pool

        close_pool()

    @classmethod
    def _restore_database_url(cls):
        authorize = getattr(cls, "_authorize_test_database", None)
        if authorize is not None:
            authorize(None)
        if cls._previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = cls._previous_database_url

    def test_every_store_initialises_twice_without_error(self):
        self.init_stores()

    def test_full_marketplace_flow(self):
        user = self.accounts.create_user(f"pg{time.time()}@example.com", "password123",
                                         "brand", "PG Brand")
        brand = self.market.upsert_brand(user["id"], brand_name="Acme", category="Beauty")
        campaign = self.market.create_campaign(brand["id"], title="Launch", description="d",
                                               budget_cents=500000, category="Beauty",
                                               deliverables="1 reel", starts_at="2026-12-10",
                                               ends_at="2026-12-20")
        self.assertEqual(campaign["brand_id"], brand["id"])
        self.assertEqual(self.market.campaigns_for_brand(brand["id"])[0]["id"], campaign["id"])

    def test_foreign_keys_are_enforced(self):
        from app.db import is_integrity_error

        try:
            self.market.upsert_brand(999999, brand_name="Ghost", category="Beauty")
        except Exception as exc:  # noqa: BLE001 - backend-specific integrity exception
            self.assertTrue(is_integrity_error(exc))
        else:
            self.fail("foreign-key violation was not raised")

    def test_evidence_roundtrip_and_tenant_filter(self):
        now = int(time.time())
        self.evidence.record("creator", 501, "followers", 1000, "API_VERIFIED", now - 60, ref="ig")
        self.evidence.record("creator", 501, "followers", 1100, "API_VERIFIED", now, ref="ig")
        self.evidence.record("creator", 502, "followers", 5000, "API_VERIFIED", now)
        change = self.evidence.change("creator", 501, "followers")
        self.assertEqual(change["delta"], 100)
        self.assertIsNone(self.evidence.change("creator", 503, "followers"))

    def test_concurrent_inserts(self):
        errors = []

        def worker(n):
            try:
                self.evidence.record("creator", 900 + n, "followers", n, "API_VERIFIED")
            except Exception as exc:  # noqa: BLE001 - collect worker errors for assertion
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.evidence.coverage("creator", 900)["followers"]["samples"], 1)

    def test_jobs_claim_once_across_connections(self):
        self.assertTrue(self.jobs.enqueue("sync_account", f"pg-{time.time()}"))
        first = self.jobs.claim()
        second = self.jobs.claim()
        self.assertIsNotNone(first)
        self.assertIsNone(second)

    def test_column_migration_preserves_existing_rows(self):
        self._validate_active_database()
        from app.db import ensure_column

        self.conn.execute("DROP TABLE IF EXISTS migration_probe")
        self.conn.execute("CREATE TABLE migration_probe (id SERIAL PRIMARY KEY, name TEXT)")
        self.conn.execute("INSERT INTO migration_probe(name) VALUES('keep me')")
        self.conn.commit()
        added = ensure_column(self.conn, "migration_probe", "note", "TEXT DEFAULT 'none'")
        self.assertTrue(added)
        self.assertFalse(ensure_column(self.conn, "migration_probe", "note", "TEXT DEFAULT 'none'"))
        row = self.conn.execute("SELECT name, note FROM migration_probe").fetchone()
        self.assertEqual(row["name"], "keep me")
        self.conn.execute("DROP TABLE migration_probe")
        self.conn.commit()

    def test_unicode_and_audit_roundtrip(self):
        user = self.accounts.create_user(f"uni{time.time()}@example.com", "password123",
                                         "creator", "Ünïcode Ñame")
        self.market.audit(user["id"], "test_event", "user", user["id"],
                          {"note": "emoji ✅ and 日本語"})
        entry = self.market.audit_log(1)[0]
        self.assertIn("日本語", json.loads(entry["meta"])["note"])
        self.assertEqual(self.accounts.by_email(user["email"])["name"], "Ünïcode Ñame")

    def test_concurrent_job_claims_are_unique(self):
        stamp = time.time()
        keys = [f"pg-conc-{stamp}-{i}" for i in range(8)]
        for key in keys:
            self.jobs.enqueue("subscription_expiry", key)
        claimed, lock = [], threading.Lock()

        def worker():
            while True:
                job = self.jobs.claim()
                if job is None or job["dedupe_key"] not in keys:
                    return
                with lock:
                    claimed.append(job["id"])

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(claimed), len(set(claimed)))
        self.assertEqual(len(set(claimed)), 8)

    def test_webhook_event_dedupe(self):
        event = f"evt_pg_{time.time()}"
        self.assertTrue(self.billing.claim_event(event))
        self.assertFalse(self.billing.claim_event(event))

    def test_order_expiry_on_postgres(self):
        self.billing.record_order(f"order_stale_{time.time()}", "creator", 701,
                                  "creator_pro", 99900)
        expired = self.billing.expire_orders(now=int(time.time()) + 48 * 3600)
        self.assertGreaterEqual(expired, 1)

    def test_subscription_activation_is_persistent(self):
        self.billing.record_order(f"order_pg_{time.time()}", "creator", 601, "creator_pro", 99900)
        order = self.billing.orders_for("creator", 601)[0]
        self.billing.mark_paid(order["order_id"], "pay_pg")
        self.assertEqual(self.billing.current("creator", 601)["plan"], "creator_pro")


    def test_notification_dedupe_is_per_owner(self):
        stamp = f"pg-note-{time.time()}"
        self.assertTrue(self.notifications.add("creator", 801, "renewal", "Soon", "", "", stamp))
        self.assertFalse(self.notifications.add("creator", 801, "renewal", "Soon", "", "", stamp))
        self.assertTrue(self.notifications.add("creator", 802, "renewal", "Soon", "", "", stamp))
        self.assertEqual(self.notifications.unread_count("creator", 801), 1)
        self.assertEqual(self.notifications.unread_count("creator", 802), 1)
        entry = self.notifications.list("creator", 801)[0]
        self.assertFalse(self.notifications.mark_read(entry["id"], "creator", 802))
        self.assertTrue(self.notifications.mark_read(entry["id"], "creator", 801))

    def test_conversations_are_isolated_and_cascade_on_delete(self):
        conversation = self.conversations.create("creator", 811, "creator", "PG thread")
        self.conversations.add_message(conversation["id"], "user", "hello")
        self.conversations.add_message(conversation["id"], "assistant", "hi", "llm")
        self.assertIsNone(self.conversations.get(conversation["id"], "creator", 812))
        self.assertIsNone(self.conversations.get(conversation["id"], "brand", 811))
        self.assertEqual(len(self.conversations.history(conversation["id"])), 2)
        self.assertFalse(self.conversations.delete(conversation["id"], "creator", 812))
        self.assertTrue(self.conversations.delete(conversation["id"], "creator", 811))
        self.assertEqual(self.conversations.messages(conversation["id"]), [])

    def test_mandate_lifecycle_persists(self):
        stamp = f"sub_pg_{time.time()}"
        self.billing.create_mandate("creator", 821, "creator_pro", stamp, 12)
        self.assertEqual(self.billing.mandate("creator", 821)["status"], "CREATED")
        end = int(time.time()) + 30 * 86400
        self.billing.update_mandate(stamp, event="subscription.activated", status="ACTIVE",
                                    paid_count=1, current_end=end)
        self.billing.activate_until("creator", 821, "creator_pro", end)
        mandate = self.billing.mandate("creator", 821)
        self.assertEqual(mandate["paid_count"], 1)
        self.assertEqual(int(self.billing.current("creator", 821)["expires_at"]), end)
        self.billing.revoke("creator", 821)
        self.assertEqual(self.billing.current("creator", 821)["status"], "CANCELLED")
        self.assertEqual(self.billing.entitlement("creator", 821)["plan"], "creator_free")

    def test_concurrent_webhook_claims_only_once(self):
        event = f"evt_pg_concurrent_{time.time()}"
        results: list[bool] = []
        lock = threading.Lock()

        def worker():
            try:
                claimed = self.billing.claim_event(event)
            except Exception:  # noqa: BLE001 - a failed claim is reported as false
                claimed = False
            with lock:
                results.append(claimed)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(1 for value in results if value), 1)

    def test_session_tokens_are_stored_as_digests(self):
        import hashlib
        user = self.accounts.create_user(f"pg-session-{time.time()}@example.com",
                                         "password123", "creator", "Session")
        token = self.accounts.create_session(user["id"])
        row = self.conn.execute("SELECT token FROM sessions WHERE user_id=?",
                                (user["id"],)).fetchone()
        self.assertNotEqual(row["token"], token)
        self.assertEqual(row["token"], hashlib.sha256(token.encode()).hexdigest())
        self.assertIsNotNone(self.accounts.session_user(token))
        self.accounts.delete_session(token)
        self.assertIsNone(self.accounts.session_user(token))

    def test_campaigns_are_not_visible_across_brands(self):
        first = self.accounts.create_user(f"pg-brand-a-{time.time()}@example.com",
                                          "password123", "brand", "A")
        second = self.accounts.create_user(f"pg-brand-b-{time.time()}@example.com",
                                           "password123", "brand", "B")
        brand_a = self.market.upsert_brand(first["id"], brand_name="A", category="Beauty")
        brand_b = self.market.upsert_brand(second["id"], brand_name="B", category="Beauty")
        self.market.create_campaign(brand_a["id"], title="Only A", description="d",
                                    budget_cents=100000, category="Beauty",
                                    deliverables="1 reel", starts_at="2026-12-10",
                                    ends_at="2026-12-20")
        self.assertEqual(len(self.market.campaigns_for_brand(brand_a["id"])), 1)
        self.assertEqual(len(self.market.campaigns_for_brand(brand_b["id"])), 0)

    def test_legacy_import_rehearsal_duplicate_retry_and_conflict_rollback(self):
        import psycopg
        from psycopg.rows import dict_row

        from app.social import encrypt
        from scripts.db_import import (
            ImportSafetyError,
            _source_rows,
            _validate_supported_row_types,
            _validate_tokens,
            import_rows,
        )

        saved = (
            os.environ.get("META_TOKEN_ENCRYPTION_KEY"),
            os.environ.get("TOKEN_ENCRYPTION_KEY"),
        )
        test_key = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
        os.environ["META_TOKEN_ENCRYPTION_KEY"] = test_key
        os.environ["TOKEN_ENCRYPTION_KEY"] = test_key
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with sqlite3.connect(root / "accounts.db") as db:
                    db.execute(
                        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT,"
                        " password_hash TEXT, salt TEXT, role TEXT, name TEXT,"
                        " created_at INTEGER, provider TEXT, account_status TEXT,"
                        " verification_status TEXT, email_verified INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE sessions (token TEXT PRIMARY KEY, user_id INTEGER,"
                        " created_at INTEGER, expires_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE provider_identities (id INTEGER PRIMARY KEY, user_id INTEGER,"
                        " provider TEXT, provider_subject TEXT, email TEXT,"
                        " profile_picture_url TEXT, created_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE login_events (id INTEGER PRIMARY KEY, user_id INTEGER,"
                        " email TEXT, provider TEXT, success INTEGER, ip_address TEXT,"
                        " user_agent TEXT, failure_reason TEXT, created_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE account_recovery_tokens (id INTEGER PRIMARY KEY,"
                        " user_id INTEGER, purpose TEXT, token_digest TEXT, expires_at INTEGER,"
                        " used_at INTEGER, created_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO users VALUES(9001,'legacy-import@example.com','hash','salt',"
                        "'creator','Legacy Import',1,'email','ACTIVE','VERIFIED',1)"
                    )
                    db.execute(
                        "INSERT INTO sessions VALUES('legacy-session',9001,1,2147483600)"
                    )
                    db.execute(
                        "INSERT INTO provider_identities VALUES(9001,9001,'google',"
                        "'legacy-google-sub','legacy-import@example.com','',1)"
                    )
                    db.execute(
                        "INSERT INTO login_events VALUES(9001,9001,"
                        "'legacy-import@example.com','email',1,'127.0.0.1','test','',1)"
                    )
                    db.execute(
                        "INSERT INTO account_recovery_tokens VALUES(9001,9001,'verify',"
                        "'00000000000000000000000000000000000000000000000000',2147483600,"
                        "NULL,1)"
                    )

                with sqlite3.connect(root / "marketplace.db") as db:
                    db.execute(
                        "CREATE TABLE brand_profiles (id INTEGER PRIMARY KEY, user_id INTEGER,"
                        " brand_name TEXT, website TEXT, category TEXT, about TEXT,"
                        " created_at INTEGER, phone TEXT, country TEXT, state TEXT,"
                        " city TEXT, profile_picture_url TEXT, verification_status TEXT,"
                        " account_status TEXT, profile_completion INTEGER, contact_name TEXT,"
                        " logo_url TEXT)"
                    )
                    db.execute(
                        "INSERT INTO brand_profiles VALUES(9001,9001,'Legacy Brand','','Tech','',"
                        "1,'','','','','','VERIFIED','ACTIVE',50,'Legacy Brand','')"
                    )
                    db.execute(
                        "CREATE TABLE campaigns (id INTEGER PRIMARY KEY, brand_id INTEGER,"
                        " title TEXT, description TEXT, category TEXT, budget_cents INTEGER,"
                        " currency TEXT, deliverables TEXT, starts_at TEXT, ends_at TEXT,"
                        " status TEXT, created_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO campaigns VALUES(9001,9001,'Legacy Campaign','Reusable',"
                        "'Tech',100000,'INR','1 post','2026-12-01','2026-12-31','OPEN',1)"
                    )
                    db.execute(
                        "CREATE TABLE creator_profiles (id INTEGER PRIMARY KEY, user_id INTEGER,"
                        " ig_username TEXT, display_name TEXT, category TEXT, followers INTEGER,"
                        " engagement_rate REAL, created_at INTEGER, updated_at INTEGER,"
                        " location TEXT, bio TEXT, portfolio_url TEXT, source_label TEXT,"
                        " phone TEXT, country TEXT, state TEXT, city TEXT,"
                        " profile_picture_url TEXT, verification_status TEXT,"
                        " account_status TEXT, profile_completion INTEGER, full_name TEXT)"
                    )
                    db.execute(
                        "INSERT INTO creator_profiles VALUES(9001,9001,'legacyimport',"
                        "'Legacy Import','Tech',1000,2.5,1,1,'','','','CREATOR_REPORTED',"
                        "'','','','','','VERIFIED','ACTIVE',50,'Legacy Import')"
                    )
                    db.execute(
                        "CREATE TABLE collaborations (id INTEGER PRIMARY KEY, campaign_id INTEGER,"
                        " creator_id INTEGER, agreed_cents INTEGER, attributed_followers INTEGER,"
                        " status TEXT, started_at INTEGER, created_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO collaborations VALUES(9001,9001,9001,50000,100,"
                        "'ACTIVE',1,1)"
                    )
                    db.execute(
                        "CREATE TABLE payments (id INTEGER PRIMARY KEY, collaboration_id INTEGER,"
                        " amount_cents INTEGER, kind TEXT, status TEXT, proof_url TEXT,"
                        " note TEXT, paid_at INTEGER, created_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO payments VALUES(9001,9001,50000,'manual','PAID','',"
                        "'legacy payment',1,1)"
                    )

                with sqlite3.connect(root / "billing.db") as db:
                    db.execute(
                        "CREATE TABLE subscriptions (id INTEGER PRIMARY KEY, owner_type TEXT,"
                        " owner_id INTEGER, plan TEXT, status TEXT, started_at INTEGER,"
                        " expires_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE subscription_orders (id INTEGER PRIMARY KEY, order_id TEXT,"
                        " owner_type TEXT, owner_id INTEGER, plan TEXT, amount_paise INTEGER,"
                        " status TEXT, payment_id TEXT, created_at INTEGER, verified_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE mandates (id INTEGER PRIMARY KEY, owner_type TEXT,"
                        " owner_id INTEGER, plan TEXT, subscription_id TEXT, status TEXT,"
                        " total_count INTEGER, paid_count INTEGER, current_start INTEGER,"
                        " current_end INTEGER, charge_at INTEGER, created_at INTEGER,"
                        " updated_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE webhook_events (event_id TEXT PRIMARY KEY, provider TEXT,"
                        " received_at INTEGER, status TEXT, attempts INTEGER, last_error TEXT,"
                        " completed_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE usage_counters (id INTEGER PRIMARY KEY, owner_type TEXT,"
                        " owner_id INTEGER, feature TEXT, period TEXT, used INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO subscriptions VALUES(9001,'creator',9001,"
                        "'creator_pro','ACTIVE',1,2147483600)"
                    )
                    db.execute(
                        "INSERT INTO subscription_orders VALUES(9001,'legacy-order',"
                        "'creator',9001,'creator_pro',99900,'PAID','legacy-payment',1,1)"
                    )
                    db.execute(
                        "INSERT INTO mandates VALUES(9001,'creator',9001,'creator_pro',"
                        "'legacy-mandate','ACTIVE',12,1,1,2147483600,2147483600,1,1)"
                    )
                    db.execute(
                        "INSERT INTO webhook_events VALUES("
                        "'legacy-webhook','razorpay',1,'COMPLETED',1,'',1)"
                    )
                    db.execute(
                        "INSERT INTO usage_counters VALUES("
                        "9001,'creator',9001,'ai_questions_per_day','2026-12-31',1)"
                    )

                with sqlite3.connect(root / "social.db") as db:
                    db.execute(
                        "CREATE TABLE social_accounts (id INTEGER PRIMARY KEY, owner_type TEXT,"
                        " owner_id INTEGER, ig_user_id TEXT, username TEXT, account_type TEXT,"
                        " status TEXT, connected_at INTEGER)"
                    )
                    db.execute(
                        "CREATE TABLE oauth_tokens (id INTEGER PRIMARY KEY, account_id INTEGER,"
                        " ciphertext TEXT, scopes TEXT, expires_at INTEGER, revoked_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO social_accounts VALUES(9001,'creator',9001,"
                        "'1789001','legacyimport','MEDIA','CONNECTED',1)"
                    )
                    db.execute(
                        "INSERT INTO oauth_tokens VALUES(9001,9001,?,?,NULL,NULL)",
                        (encrypt("legacy-disposable-token"), ""),
                    )

                with sqlite3.connect(root / "instagram_login.db") as db:
                    db.execute(
                        "CREATE TABLE instagram_login (id INTEGER PRIMARY KEY,"
                        " access_token TEXT, user_id TEXT, username TEXT,"
                        " obtained_at INTEGER, expires_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO instagram_login VALUES(1,?,?, 'legacyinstagram',1,NULL)",
                        (encrypt("legacy-instagram-token"), "1789001"),
                    )

                with sqlite3.connect(root / "unified_login.db") as db:
                    db.execute(
                        "CREATE TABLE unified_login (id INTEGER PRIMARY KEY,"
                        " access_token TEXT, user_id TEXT, username TEXT,"
                        " obtained_at INTEGER, expires_at INTEGER)"
                    )
                    db.execute(
                        "INSERT INTO unified_login VALUES(1,?,?, 'legacyunified',1,NULL)",
                        (encrypt("legacy-unified-token"), "1789001"),
                    )

                rows = _source_rows(root)
                _validate_supported_row_types(rows)
                legacy_tokens = _validate_tokens(rows)

                url = os.environ["TEST_DATABASE_URL"]
                with psycopg.connect(url, row_factory=dict_row) as target:
                    cleanup_tables = (
                        "account_recovery_tokens", "login_events", "moderation_notes",
                        "provider_identities", "sessions", "creator_profiles",
                        "brand_profiles", "campaigns", "collaborations", "payments",
                        "subscriptions", "subscription_orders", "mandates",
                        "webhook_events", "usage_counters", "oauth_tokens",
                        "instagram_login", "unified_login", "social_accounts", "users",
                    )
                    for table in cleanup_tables:
                        target.execute(f'DELETE FROM "{table}"')
                    target.commit()
                    target.execute(
                        "INSERT INTO users(id,email,password_hash,salt,role,name,"
                        " created_at,provider,account_status,verification_status,email_verified)"
                        " VALUES(9001,'legacy-import@example.com','hash','salt','creator',"
                        " 'Legacy Import',1,'email','ACTIVE','VERIFIED',1)"
                    )
                    target.execute(
                        "INSERT INTO creator_profiles(id,user_id,ig_username,display_name,"
                        " category,followers,engagement_rate,created_at,updated_at)"
                        " VALUES(9001,9001,'conflict','Conflict','Beauty',1,1.0,1,1)"
                    )
                    target.commit()
                    with self.assertRaises(ImportSafetyError):
                        import_rows(rows, target, legacy_tokens)
                    target.rollback()
                    remaining_session = target.execute(
                        "SELECT COUNT(*) AS count FROM sessions WHERE token='legacy-session'"
                    ).fetchone()["count"]
                    self.assertEqual(int(remaining_session), 0)

                    target.execute("DELETE FROM creator_profiles WHERE id=9001")
                    target.commit()
                    first = import_rows(rows, target, legacy_tokens)
                    self.assertGreaterEqual(first["sessions"]["inserted"], 1)
                    second = import_rows(rows, target, legacy_tokens)
                    self.assertEqual(second["users"]["inserted"], 0)

                    counts = {
                        table: target.execute(
                            f'SELECT COUNT(*) AS count FROM "{table}"'
                        ).fetchone()["count"]
                        for table in (
                            "users", "sessions", "creator_profiles", "subscriptions",
                            "subscription_orders", "mandates", "social_accounts",
                            "oauth_tokens", "instagram_login", "unified_login",
                            "payments", "webhook_events", "usage_counters",
                        )
                    }
                    self.assertGreaterEqual(counts["users"], 1)
                    self.assertGreaterEqual(counts["subscriptions"], 1)
                    self.assertGreaterEqual(counts["oauth_tokens"], 1)
                    self.assertGreaterEqual(counts["payments"], 1)
                    self.assertGreaterEqual(counts["webhook_events"], 1)
                    self.assertGreaterEqual(counts["usage_counters"], 1)
        finally:
            if saved[0] is None:
                os.environ.pop("META_TOKEN_ENCRYPTION_KEY", None)
            else:
                os.environ["META_TOKEN_ENCRYPTION_KEY"] = saved[0]
            if saved[1] is None:
                os.environ.pop("TOKEN_ENCRYPTION_KEY", None)
            else:
                os.environ["TOKEN_ENCRYPTION_KEY"] = saved[1]

    def test_postgres_failed_migration_rolls_back_and_is_not_ledgered(self):
        from app.db import MigrationError, Migrations

        migration = Migrations(self.conn, "migration_probe")
        script = (
            "CREATE TABLE migration_rollback_probe "
            "(id SERIAL PRIMARY KEY, value TEXT); "
            "INSERT INTO missing_table VALUES (1)"
        )
        with self.assertRaises(MigrationError):
            migration.run({1: script})
        row = self.conn.execute(
            "SELECT to_regclass('migration_rollback_probe') AS name"
        ).fetchone()
        self.assertIsNone(row["name"])
        self.assertEqual(migration.applied(), set())

    def test_postgres_case_insensitive_sort_queries(self):
        self.accounts.create_user(
            f"pg-sort-z-{time.time()}@example.com", "password123", "creator", "zeta"
        )
        self.accounts.create_user(
            f"pg-sort-a-{time.time()}@example.com", "password123", "creator", "Alpha"
        )
        users = self.accounts.admin_users(sort="name", limit=100)
        names = [row["name"] for row in users if row["name"] in ("zeta", "Alpha")]
        self.assertEqual(names, ["Alpha", "zeta"])

        brand_owner = self.accounts.create_user(
            f"pg-sort-brand-{time.time()}@example.com",
            "password123",
            "brand",
            "Brand Sort",
        )
        self.market.upsert_brand(
            brand_owner["id"],
            brand_name="zulu",
            category="Beauty",
        )
        brands = self.market.search_brands(sort="name")
        self.assertIn("zulu", [row["brand_name"] for row in brands])

    def test_key_indexes_exist(self):
        rows = self.conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname='public'").fetchall()
        names = {row["indexname"] for row in rows}
        for expected in ("idx_notifications_dedupe", "idx_conversations_owner",
                         "idx_messages_conversation", "idx_mandates_owner"):
            self.assertIn(expected, names)
