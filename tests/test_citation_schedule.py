from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import update_citation_metrics as updater
from enrich_publication_links import author_matches
from update_citation_metrics import (
    KEYCHAIN_COMMAND,
    KEYCHAIN_SERVICE,
    get_file_api_key,
    get_keychain_api_key,
    interval_days,
    is_due,
    next_month,
)


class CitationScheduleTests(unittest.TestCase):
    def test_next_check_summary_uses_source_dates_and_earliest_eligible_doi(self) -> None:
        args = SimpleNamespace(limit=None, source="both", force=False, write=False,
                               wos_thursday_schedule=False)
        publications = [{"doi": "10.1000/a", "year": 2025},
                        {"doi": "10.1000/b", "year": 2000},
                        {"doi": "10.1000/excluded", "year": 2025,
                         "citation_updates_excluded": True}]
        links = {item["doi"]: {"openalex": "link", "scopus": "link"} for item in publications}
        metrics = {
            "10.1000/a": {"openalex": 1, "scopus": 1, "openalex_as_of": "2026-12-10",
                          "scopus_as_of": "2026-12-12"},
            "10.1000/b": {"openalex": 1, "scopus": 1, "as_of": "2026-12-10"},
        }
        with (
            patch.object(updater, "date", wraps=date) as clock,
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value=links),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            clock.today.return_value = date(2026, 12, 15)
            self.assertEqual(updater.run_update(args), 0)
        output = "\n".join(logs.output)
        self.assertIn("openalex: next eligible check in 2 day(s) (2026-12-17)", output)
        self.assertIn("scopus: next eligible check in 4 day(s) (2026-12-19)", output)

    def test_next_check_summary_uses_saved_results_and_keeps_failures_due(self) -> None:
        args = SimpleNamespace(limit=None, source="both", force=False, write=True,
                               wos_thursday_schedule=False, scopus_key_file=None)
        publications = [{"doi": "10.1000/a", "year": 2025}]
        links = {"10.1000/a": {"openalex": "link", "scopus": "link"}}
        metrics = {"10.1000/a": {"openalex": 1, "scopus": 1, "as_of": "2026-11-01"}}
        with (
            patch.object(updater, "date", wraps=date) as clock,
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value=links),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            patch.object(updater, "resolve_openalex_records", return_value=({"10.1000/a": {"citations": 2}}, [])),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_citation_count", side_effect=RuntimeError("unavailable")),
            patch.object(updater, "save_metrics"),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            clock.today.return_value = date(2026, 12, 15)
            self.assertEqual(updater.run_update(args), 1)
        output = "\n".join(logs.output)
        self.assertIn("openalex: next eligible check in 7 day(s) (2026-12-22)", output)
        self.assertIn("scopus: next eligible check in 0 day(s) (already due)", output)

    def test_next_check_respects_age_transition_at_new_year(self) -> None:
        record = {"openalex": 1, "openalex_as_of": "2026-12-26"}
        for year, expected in ((2022, date(2027, 1, 9)),
                               (2012, date(2027, 1, 16)),
                               (1997, date(2027, 1, 26))):
            with self.subTest(year=year):
                self.assertEqual(updater.next_source_check(record, "10.1000/a", "openalex",
                                                           year, date(2026, 12, 30)), expected)

    def test_dry_run_countdown_reflects_saved_not_simulated_updates(self) -> None:
        args = SimpleNamespace(limit=None, source="openalex", force=False, write=False,
                               wos_thursday_schedule=False)
        with (
            patch.object(updater, "load_publications", return_value=[{"doi": "10.1000/a", "year": 2025}]),
            patch.object(updater, "load_links", return_value={"10.1000/a": {"openalex": "link"}}),
            patch.object(updater, "load_citation_metrics", return_value={}),
            patch.object(updater, "resolve_openalex_records", return_value=({"10.1000/a": {"citations": 2}}, [])),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 0)
        output = "\n".join(logs.output)
        self.assertIn("openalex: next eligible check in 0 day(s) (already due)", output)
        self.assertIn("scopus: next eligible check unavailable (no linked publications)", output)

    def test_invalid_date_is_reported_instead_of_guessing_next_check(self) -> None:
        with self.assertLogs(updater.LOGGER, level="INFO") as logs:
            updater.log_next_source_checks(
                {"10.1000/a": 2025}, {"10.1000/a": {"openalex": "link"}},
                {"10.1000/a": {"openalex": 1, "openalex_as_of": "invalid"}},
                {}, set(), date(2026, 12, 15),
            )
        output = "\n".join(logs.output)
        self.assertIn("invalid openalex check date", output)
        self.assertIn("openalex: next eligible check unavailable (invalid check date)", output)

    def test_author_selection_matches_typographic_hyphen(self) -> None:
        self.assertTrue(author_matches(["Irene Casademont‐Reig"], "Irene Casademont-Reig"))
        self.assertFalse(author_matches(["Irene Casademont‐Reig"], "Irene Different-Reig"))

    def test_intervals_follow_publication_age(self) -> None:
        today = date(2026, 12, 7)
        for year, expected in ((2026, 7), (2022, 7), (2021, 14), (2012, 14),
                               (2011, 21), (1997, 21), (1996, None)):
            with self.subTest(year=year):
                self.assertEqual(interval_days(year, today), expected)

    def test_due_dates_at_each_age_boundary(self) -> None:
        for source in ("openalex", "scopus", "wos"):
            metrics = {source: 10, f"{source}_as_of": "2026-01-01"}
            for year, due in ((2022, date(2026, 1, 8)), (2021, date(2026, 1, 15)),
                              (2011, date(2026, 1, 22)), (1996, date(2026, 2, 1))):
                with self.subTest(source=source, year=year):
                    self.assertFalse(is_due(metrics, "10.1/example", source, year,
                                            date.fromordinal(due.toordinal() - 1), False))
                    self.assertTrue(is_due(metrics, "10.1/example", source, year, due, False))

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
        today = date(2026, 12, 15)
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

    def test_recent_and_monthly_publications_are_both_checked_when_due(self) -> None:
        args = SimpleNamespace(limit=None, source="openalex", force=False, write=False,
                               wos_thursday_schedule=False)
        publications = [{"doi": "10.1000/recent", "year": 2025},
                        {"doi": "10.1000/monthly", "year": 1990}]
        links = {item["doi"]: {"openalex": "link"} for item in publications}
        metrics = {item["doi"]: {"openalex": 1, "openalex_as_of": "2026-11-01"}
                   for item in publications}
        with (
            patch.object(updater, "date", wraps=date) as clock,
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value=links),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            patch.object(updater, "resolve_openalex_records", return_value=({}, [])) as lookup,
        ):
            clock.today.return_value = date(2026, 12, 15)
            self.assertEqual(updater.run_update(args), 0)
        self.assertCountEqual(lookup.call_args.args[0], ["10.1000/recent", "10.1000/monthly"])

    def test_mercero_changes_include_title_source_and_previous_count(self) -> None:
        args = SimpleNamespace(limit=None, source="both", force=True, write=True,
                               wos_thursday_schedule=False, scopus_key_file=None)
        publications = [
            {"doi": "10.1000/a", "year": 2025, "title": "Mercero article",
             "authors": ["J. M. Mercero"]},
            {"doi": "10.1000/b", "year": 2025, "title": "Other article",
             "authors": ["Other Author"]},
            {"doi": "10.1000/c", "year": 2025, "title": "Profile match",
             "profile_ids": ["jose-m-mercero"]},
        ]
        links = {item["doi"]: {"openalex": "link", "scopus": "link"} for item in publications}
        metrics = {
            "10.1000/a": {"openalex": 2, "scopus": 4},
            "10.1000/b": {"openalex": 2, "scopus": 4},
            "10.1000/c": {"openalex": 2, "scopus": 4},
        }
        with (
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value=links),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            patch.object(updater, "resolve_openalex_records", return_value=(
                {doi: {"citations": 3} for doi in links}, [],
            )),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_citation_count", side_effect=[4, 5, 6]),
            patch.object(updater, "save_metrics"),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 0)
        changes = [line for line in logs.output if "Jose M. Mercero citation change" in line]
        self.assertEqual(len(changes), 3)
        self.assertTrue(any("openalex | 10.1000/a | Mercero article | 2 -> 3" in line for line in changes))
        self.assertTrue(any("openalex | 10.1000/c | Profile match | 2 -> 3" in line for line in changes))
        self.assertTrue(any("scopus | 10.1000/c | Profile match | 4 -> 6" in line for line in changes))
        self.assertFalse(any("Other article" in line for line in changes))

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
