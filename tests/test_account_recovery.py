from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import webapp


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
