from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import get_settings, load_dotenv, normalize_adsense_publisher_id


class DotenvTest(unittest.TestCase):
    def test_adsense_publisher_id_is_normalized(self) -> None:
        for value, expected in (
            ("pub-1234567890123456", "pub-1234567890123456"),
            ("ca-pub-1234567890123456", "pub-1234567890123456"),
            ("1234567890123456", "pub-1234567890123456"),
            ("pub-123", ""),
            ("", ""),
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_adsense_publisher_id(value), expected)

    def test_adsense_publisher_environment_is_used(self) -> None:
        with patch.dict(
            os.environ,
            {
                "ADSENSE_PUBLISHER_ID": "ca-pub-1234567890123456",
                "ADSENSE_CLIENT": "",
                "GOOGLE_ADSENSE_CLIENT": "",
            },
        ):
            get_settings.cache_clear()
            try:
                self.assertEqual(
                    get_settings().adsense_publisher_id,
                    "pub-1234567890123456",
                )
            finally:
                get_settings.cache_clear()

    def test_adsense_client_requires_a_valid_publisher_id(self) -> None:
        for value, expected in (
            ("ca-pub-1234567890123456", "ca-pub-1234567890123456"),
            ("ca-pub-123", ""),
            ("not-a-publisher", ""),
            ("", ""),
        ):
            with self.subTest(value=value), patch.dict(
                os.environ,
                {"ADSENSE_CLIENT": value, "GOOGLE_ADSENSE_CLIENT": ""},
            ):
                get_settings.cache_clear()
                try:
                    self.assertEqual(get_settings().adsense_client, expected)
                finally:
                    get_settings.cache_clear()

    def test_loads_values_without_overriding_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# comment\n"
                "export A=1\n"
                "B = 'two'\n"
                'C="three"\n'
                "D=\n"
                "not a pair\n",
                encoding="utf-8",
            )
            backup = dict(os.environ)
            try:
                os.environ.pop("A", None)
                os.environ["B"] = "keep"
                loaded = load_dotenv(path)
                self.assertEqual(os.environ["A"], "1")
                self.assertEqual(os.environ["B"], "keep")
                self.assertEqual(os.environ["C"], "three")
                self.assertEqual(os.environ["D"], "")
                self.assertEqual(loaded, 3)
            finally:
                os.environ.clear()
                os.environ.update(backup)

    def test_missing_file_is_ignored(self) -> None:
        self.assertEqual(load_dotenv(Path("/nonexistent/.env")), 0)


if __name__ == "__main__":
    unittest.main()
