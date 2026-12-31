from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import webapp


def csrf(page: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', page)
    if not match:
        raise AssertionError("CSRF token missing")
    return match.group(1)


class AdminMarketplaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        webapp.init(Path(self.tmp.name))
        self.client = TestClient(webapp._web().app)

        self.brand = webapp.accounts.create_user(
            "brand-record@example.com", "password123", "brand", "Brand Record"
        )
        webapp.market.upsert_brand(
            self.brand["id"], brand_name="Record Brand", contact_name="Brand Owner",
            category="Beauty", country="India", state="Maharashtra", city="Pune",
            website="https://brand.example.com", about="A real persisted brand profile",
        )
        self.creator = webapp.accounts.create_user(
            "creator-record@example.com", "password123", "creator", "Creator Record"
        )
        webapp.market.upsert_creator(
            self.creator["id"], ig_username="recordcreator", display_name="Creator Record",
            category="Beauty", location="Pune, Maharashtra, India",
            followers=12500, engagement_rate=3.8,
        )
        self.admin = webapp.accounts.create_user(
            "admin-record@example.com", "password123", "admin", "Audit Admin"
        )

    def tearDown(self) -> None:
        self.client.close()
        webapp.close_stores()
        self.tmp.cleanup()

    def login(self, email: str, password: str = "password123") -> TestClient:
        page = self.client.get("/login").text
        response = self.client.post("/login", data={
            "email": email, "password": password, "csrf": csrf(page)
        }, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        return self.client

    def test_admin_sees_brand_creator_details_and_persists_actions(self) -> None:
        self.login("admin-record@example.com")

        users_page = self.client.get("/admin/users")
        self.assertEqual(users_page.status_code, 200)
        self.assertIn("Record Brand", users_page.text)
        self.assertIn("Creator Record", users_page.text)

        brand_detail = self.client.get(f"/admin/users/{self.brand['id']}")
        creator_detail = self.client.get(f"/admin/users/{self.creator['id']}")
        self.assertEqual(brand_detail.status_code, 200)
        self.assertIn("Record Brand", brand_detail.text)
        self.assertIn("brand-record@example.com", brand_detail.text)
        self.assertEqual(creator_detail.status_code, 200)
        self.assertIn("recordcreator", creator_detail.text)
        self.assertIn("creator-record@example.com", creator_detail.text)

        action_page = self.client.get(f"/admin/users/{self.creator['id']}").text
        response = self.client.post(
            f"/admin/users/{self.creator['id']}/action",
            data={"action": "SUSPEND", "note": "Audit suspension", "csrf": csrf(action_page)},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        updated = webapp.accounts.user(self.creator["id"])
        self.assertEqual(updated["account_status"], "SUSPENDED")

        detail_page = self.client.get(f"/admin/users/{self.creator['id']}").text
        reactivate = self.client.post(
            f"/admin/users/{self.creator['id']}/action",
            data={"action": "REACTIVATE", "csrf": csrf(detail_page)},
            follow_redirects=False,
        )
        self.assertEqual(reactivate.status_code, 303)
        updated = webapp.accounts.user(self.creator["id"])
        self.assertEqual(updated["account_status"], "ACTIVE")

    def test_creator_discovers_persisted_brand_profile(self) -> None:
        self.login("creator-record@example.com")
        listing = self.client.get("/app/brands?q=Record&category=Beauty&location=Pune")
        self.assertEqual(listing.status_code, 200)
        self.assertIn("Record Brand", listing.text)

        detail = self.client.get(f"/app/brands/{webapp.market.brand_by_user(self.brand['id'])['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("Record Brand", detail.text)
        self.assertIn("A real persisted brand profile", detail.text)


if __name__ == "__main__":
    unittest.main()
