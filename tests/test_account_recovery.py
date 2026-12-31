from __future__ import annotations

import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import webapp
from app.accounts import AccountStore
from app.config import get_settings


def csrf(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    return match.group(1) if match else ""


class AccountRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        webapp.init(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        webapp.close_stores()
        cls.tmp.cleanup()

    def test_fresh_account_database_has_sequential_migrations(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp) / "accounts.db")
            self.addCleanup(store.close)
            versions = store._db.execute(
                "SELECT version FROM db_migrations WHERE component='accounts'"
                " ORDER BY version"
            ).fetchall()
            self.assertEqual([int(row["version"]) for row in versions], [1, 2, 3])
            columns = {
                row["name"] for row in store._db.execute("PRAGMA table_info(users)").fetchall()
            }
            self.assertIn("email_verified", columns)
            table = store._db.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type='table' AND name='account_recovery_tokens'"
            ).fetchone()
            self.assertIsNotNone(table)

    def test_legacy_pr2_v2_checksum_is_reconciled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.db"
            store = AccountStore(path)
            store._db.execute(
                "UPDATE db_migrations SET checksum=?"
                " WHERE component='accounts' AND version=2",
                (
                    __import__("hashlib").sha256(
                        b"account_email_verification_and_recovery_v2"
                    ).hexdigest(),
                ),
            )
            store._db.commit()
            store.close()

            reconciled = AccountStore(path)
            self.addCleanup(reconciled.close)
            row = reconciled._db.execute(
                "SELECT checksum FROM db_migrations"
                " WHERE component='accounts' AND version=2"
            ).fetchone()
            expected = __import__("hashlib").sha256(
                b"account_registration_fields_v2"
            ).hexdigest()
            self.assertEqual(row["checksum"], expected)
            self.assertIn(
                "provider",
                {
                    col["name"]
                    for col in reconciled._db.execute(
                        "PRAGMA table_info(users)"
                    ).fetchall()
                },
            )

    def test_existing_users_preserve_data_through_v2_and_v3(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.db"
            with sqlite3.connect(path) as connection:
                connection.execute(
                    "CREATE TABLE users ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "email TEXT NOT NULL UNIQUE,"
                    "password_hash TEXT NOT NULL,"
                    "salt TEXT NOT NULL,"
                    "role TEXT NOT NULL,"
                    "name TEXT NOT NULL,"
                    "created_at INTEGER NOT NULL)"
                )
                connection.execute(
                    "INSERT INTO users"
                    "(email,password_hash,salt,role,name,created_at)"
                    " VALUES('legacy@example.com','hash','salt','creator','Legacy',1)"
                )
            store = AccountStore(path)
            self.addCleanup(store.close)
            row = store.by_email("legacy@example.com")
            self.assertEqual(row["name"], "Legacy")
            self.assertEqual(int(row["email_verified"]), 1)

    def test_password_reset_token_updates_password(self):
        owner = webapp.accounts.create_user(
            "reset@example.com", "old-password", "creator", "Reset User"
        )
        user, token = webapp.accounts.create_recovery_token(
            "reset@example.com", "reset", ttl_seconds=3600
        )
        self.assertIsNotNone(user)
        self.assertTrue(token)

        updated = webapp.accounts.consume_recovery_token(
            token or "", "reset", "new-password"
        )
        self.assertIsNotNone(updated)
        self.assertIsNotNone(webapp.accounts.authenticate(
            "reset@example.com", "new-password"
        ))
        self.assertIsNone(webapp.accounts.authenticate(
            "reset@example.com", "old-password"
        ))
        self.assertIsNone(webapp.accounts.consume_recovery_token(
            token or "", "reset", "another-password"
        ))
        self.assertEqual(owner["email"], "reset@example.com")

    def test_smtp_signup_is_pending_and_never_creates_session(self):
        client = TestClient(webapp._web().app)
        self.addCleanup(client.close)
        get_settings.cache_clear()
        with patch.dict("os.environ", {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_FROM": "noreply@example.com",
        }):
            get_settings.cache_clear()
            with patch("app.webapp.send_account_email", return_value=False):
                page = client.get("/signup?role=creator")
                token = csrf(page.text)
                response = client.post(
                    "/signup",
                    data={
                        "name": "Pending User",
                        "email": "pending@example.com",
                        "password": "password123",
                        "role": "creator",
                        "terms": "1",
                        "privacy": "1",
                        "csrf": token,
                    },
                    follow_redirects=False,
                )
            self.assertEqual(response.status_code, 200)
            self.assertIn("Verify your email", response.text)
            self.assertNotIn("isg_session", response.cookies)
            row = webapp.accounts.by_email("pending@example.com")
            self.assertEqual(int(row["email_verified"]), 0)
            self.assertEqual(str(row["verification_status"]), "PENDING")
        get_settings.cache_clear()

    def test_password_reset_route_has_generic_response_and_csrf(self):
        client = TestClient(webapp._web().app)
        self.addCleanup(client.close)
        page = client.get("/forgot-password")
        token = csrf(page.text)
        response = client.post(
            "/forgot-password",
            data={"email": "unknown@example.com", "csrf": token},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("If that account exists", response.text)

        response = client.post(
            "/forgot-password",
            data={"email": "unknown@example.com"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 400)

    def test_email_verification_token_consumes_once(self):
        owner = webapp.accounts.create_user(
            "verify@example.com", "password123", "creator", "Verify User"
        )
        _, token = webapp.accounts.create_recovery_token(
            "verify@example.com", "verify", ttl_seconds=24 * 3600
        )
        self.assertTrue(token)
        verified = webapp.accounts.consume_recovery_token(token or "", "verify")
        self.assertIsNotNone(verified)
        row = webapp.accounts.by_email("verify@example.com")
        self.assertEqual(int(row["email_verified"]), 1)
        self.assertIsNone(webapp.accounts.consume_recovery_token(token or "", "verify"))
        self.assertEqual(owner["email"], "verify@example.com")

    def test_existing_session_is_rejected_for_suspended_or_pending_user(self):
        suspended = webapp.accounts.create_user(
            "suspended-session@example.com",
            "password123",
            "creator",
            "Suspended",
            account_status="SUSPENDED",
            verification_status="VERIFIED",
            email_verified=1,
        )
        suspended_token = webapp.accounts.create_session(suspended["id"])
        client = TestClient(webapp._web().app)
        self.addCleanup(client.close)
        client.cookies.set("isg_session", suspended_token)
        self.assertEqual(client.get("/app/", follow_redirects=False).status_code, 303)

        pending = webapp.accounts.create_user(
            "pending-session@example.com",
            "password123",
            "creator",
            "Pending",
            account_status="ACTIVE",
            verification_status="PENDING",
            email_verified=0,
        )
        pending_token = webapp.accounts.create_session(pending["id"])
        client.cookies.set("isg_session", pending_token)
        self.assertEqual(client.get("/app/", follow_redirects=False).status_code, 303)

    def test_admin_verification_status_syncs_email_verified(self):
        owner = webapp.accounts.create_user(
            "admin-verify@example.com", "password123", "creator", "Admin Verify"
        )
        webapp.accounts.set_verification_status(owner["id"], "VERIFIED")
        row = webapp.accounts.user(owner["id"])
        self.assertEqual(row["verification_status"], "VERIFIED")
        self.assertEqual(int(row["email_verified"]), 1)
        webapp.accounts.set_verification_status(owner["id"], "PENDING")
        row = webapp.accounts.user(owner["id"])
        self.assertEqual(row["verification_status"], "PENDING")
        self.assertEqual(int(row["email_verified"]), 0)

    def test_request_metrics_require_admin_and_return_aggregates(self):
        admin = webapp.accounts.create_user(
            "metrics-admin@example.com", "password123", "admin", "Metrics Admin"
        )
        client = TestClient(webapp._web().app)
        self.addCleanup(client.close)

        denied = client.get("/api/metrics")
        self.assertEqual(denied.status_code, 401)

        login_page = client.get("/login")
        login_csrf = csrf(login_page.text)
        client.post(
            "/login",
            data={
                "email": "metrics-admin@example.com",
                "password": "password123",
                "csrf": login_csrf,
            },
            follow_redirects=False,
        )
        response = client.get("/api/metrics")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertGreaterEqual(payload["requests"], 1)
        self.assertIn("status_counts", payload)
        self.assertEqual(admin["role"], "admin")


if __name__ == "__main__":
    unittest.main()
