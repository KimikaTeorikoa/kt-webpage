from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from enrich_publication_links import author_matches
from update_citation_metrics import (
    KEYCHAIN_COMMAND,
    KEYCHAIN_SERVICE,
    defer_monthly_during_recent_run,
    get_file_api_key,
    get_keychain_api_key,
    interval_days,
    is_due,
    next_month,
)


class CitationScheduleTests(unittest.TestCase):
    def test_author_selection_matches_typographic_hyphen(self) -> None:
        self.assertTrue(author_matches(["Irene Casademont‐Reig"], "Irene Casademont-Reig"))
        self.assertFalse(author_matches(["Irene Casademont‐Reig"], "Irene Different-Reig"))

    def test_intervals_follow_publication_age(self) -> None:
        today = date(2026, 12, 7)
        self.assertEqual(interval_days(2017, today), 15)
        self.assertEqual(interval_days(2016, today), 21)
        self.assertIsNone(interval_days(2006, today))

    def test_monthly_interval_handles_short_months_and_year_boundary(self) -> None:
        self.assertEqual(next_month(date(2026, 1, 31)), date(2026, 2, 28))
        self.assertEqual(next_month(date(2026, 12, 31)), date(2027, 1, 31))

    def test_each_source_uses_its_own_last_check_date(self) -> None:
        metrics = {
            "openalex": 10,
            "scopus": 11,
            "openalex_as_of": "2026-12-01",
            "scopus_as_of": "2026-12-07",
        }
        today = date(2026, 12, 16)
        self.assertTrue(is_due(metrics, "10.1/example", "openalex", 2021, today, False))
        self.assertFalse(is_due(metrics, "10.1/example", "scopus", 2021, today, False))

    def test_legacy_date_is_used_only_when_source_count_exists(self) -> None:
        metrics = {"openalex": 10, "as_of": "2026-12-01"}
        self.assertFalse(
            is_due(metrics, "10.1/example", "openalex", 2021, date(2026, 12, 10), False)
        )
        self.assertTrue(
            is_due(metrics, "10.1/example", "scopus", 2021, date(2026, 12, 10), False)
        )

    def test_monthly_doi_is_deferred_when_recent_doi_is_due(self) -> None:
        due = {
            "openalex": ["recent", "monthly"],
            "scopus": ["recent", "monthly"],
        }
        years = {"recent": 2018, "monthly": 2000}
        deferred = defer_monthly_during_recent_run(due, years, date(2027, 3, 7), False)
        self.assertEqual(deferred, 1)
        self.assertEqual(due, {"openalex": ["recent"], "scopus": ["recent"]})

    def test_force_mode_does_not_defer_monthly_pilot_records(self) -> None:
        due = {"openalex": ["recent", "monthly"]}
        years = {"recent": 2018, "monthly": 2000}
        deferred = defer_monthly_during_recent_run(due, years, date(2027, 3, 7), True)
        self.assertEqual(deferred, 0)
        self.assertEqual(due, {"openalex": ["recent", "monthly"]})

    @patch("update_citation_metrics.subprocess.run")
    def test_reads_api_key_from_keychain_without_printing_it(self, run: MagicMock) -> None:
        run.return_value = SimpleNamespace(stdout="fresh-test-key\n")
        self.assertEqual(get_keychain_api_key(), "fresh-test-key")
        run.assert_called_once_with(
            [KEYCHAIN_COMMAND, "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_key_file_must_be_private_and_nonempty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "key"
            path.write_text("test-key\n", encoding="utf-8")
            path.chmod(0o600)
            self.assertEqual(get_file_api_key(path), "test-key")
            path.chmod(0o644)
            with self.assertRaisesRegex(RuntimeError, "private"):
                get_file_api_key(path)
            path.chmod(0o600)
            path.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "empty"):
                get_file_api_key(path)


if __name__ == "__main__":
    unittest.main()
