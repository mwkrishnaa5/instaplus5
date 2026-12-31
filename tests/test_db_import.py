from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.db_import import (
    ImportSafetyError,
    inventory_source_databases,
    validate_target,
)


class ImportTargetSafetyTests(unittest.TestCase):
    def test_requires_disposable_confirmation(self):
        with self.assertRaises(ImportSafetyError) as error:
            validate_target(
                "postgresql://user:private-marker@localhost/ok_migration",
                {},
            )
        self.assertNotIn("private-marker", str(error.exception))

    def test_remote_target_requires_exact_host_approval(self):
        url = "postgresql://user:private-marker@db.internal/ok_migration"
        approved = {
            "ISG_CONFIRM_DISPOSABLE_MIGRATION": "1",
            "ISG_DISPOSABLE_MIGRATION_HOST": "other.internal",
        }
        with self.assertRaises(ImportSafetyError):
            validate_target(url, approved)
        approved["ISG_DISPOSABLE_MIGRATION_HOST"] = "db.internal"
        self.assertEqual(
            validate_target(url, approved),
            ("db.internal", "ok_migration"),
        )

    def test_production_like_or_query_overridden_targets_are_rejected(self):
        approved = {"ISG_CONFIRM_DISPOSABLE_MIGRATION": "1"}
        with self.assertRaises(ImportSafetyError):
            validate_target(
                "postgresql://user:private-marker@localhost/instastorygo_test",
                approved,
            )
        with self.assertRaises(ImportSafetyError):
            validate_target(
                "postgresql://user:private-marker@localhost/ok_migration?host=override",
                approved,
            )

    def test_inventory_covers_unified_login_and_auxiliary_account_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for filename, table in (
                ("accounts.db", "users"),
                ("accounts.db", "provider_identities"),
                ("accounts.db", "login_events"),
                ("accounts.db", "moderation_notes"),
                ("accounts.db", "account_recovery_tokens"),
                ("unified_login.db", "unified_login"),
                ("instagram_login.db", "instagram_login"),
            ):
                path = root / filename
                with sqlite3.connect(path) as conn:
                    conn.execute(
                        f'CREATE TABLE IF NOT EXISTS "{table}" (id INTEGER PRIMARY KEY)'
                    )
            inventory = inventory_source_databases(root)
            account = inventory["accounts.db"]
            self.assertIn("users", account["imported_tables"])
            self.assertIn("provider_identities", account["imported_tables"])
            self.assertIn("account_recovery_tokens", account["imported_tables"])
            self.assertEqual(account["unmapped_tables"], [])
            unified = inventory["unified_login.db"]
            self.assertIn("unified_login", unified["imported_tables"])
            self.assertEqual(unified["unmapped_tables"], [])

    def test_supported_row_types_rejects_blob_values(self):
        from scripts.db_import import _validate_supported_row_types

        with self.assertRaises(ImportSafetyError):
            _validate_supported_row_types({
                "users": [{"id": 1, "email": "test@example.com", "name": b"\x00"}]
            })


if __name__ == "__main__":
    unittest.main()
