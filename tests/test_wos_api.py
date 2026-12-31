from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import update_citation_metrics as updater
import store_wos_key
from wos_api import WosFatalError, fetch_wos_citations


class WosApiTests(unittest.TestCase):
    def test_cron_arguments_are_accepted(self) -> None:
        with patch.object(sys, "argv", [
            "update_citation_metrics.py", "--source", "wos",
            "--wos-thursday-schedule", "--write", "--quiet",
            "--wos-key-file", "/example/private-key",
        ]):
            args = updater.parse_args()
        self.assertEqual(args.source, "wos")
        self.assertTrue(args.wos_thursday_schedule)
        self.assertTrue(args.write)
        self.assertTrue(args.quiet)
        self.assertEqual(args.wos_key_file, Path("/example/private-key"))

    def response(self, count: int = 0) -> io.BytesIO:
        return io.BytesIO(json.dumps({
            "metadata": {"total": 1},
            "hits": [{
                "uid": "WOS:000123",
                "identifiers": {"doi": "10.1000/example"},
                "citations": [{"db": "WOS", "count": count}],
            }],
        }).encode())

    @patch("wos_api.urllib.request.urlopen")
    def test_exact_doi_and_zero_count(self, urlopen) -> None:
        urlopen.return_value = self.response()
        count, url = fetch_wos_citations("10.1000/example", "secret")
        self.assertEqual((count, url), (0, "https://www.webofscience.com/wos/woscc/full-record/WOS:000123"))
        request = urlopen.call_args.args[0]
        self.assertIn("DO%3D%2210.1000%2Fexample%22", request.full_url)

    @patch("wos_api.urllib.request.urlopen")
    def test_mismatch_and_missing_entitlement(self, urlopen) -> None:
        urlopen.return_value = self.response()
        with self.assertRaisesRegex(RuntimeError, "exact DOI matches"):
            fetch_wos_citations("10.1000/other", "secret")
        payload = json.loads(self.response().read())
        del payload["hits"][0]["citations"]
        urlopen.return_value = io.BytesIO(json.dumps(payload).encode())
        with self.assertRaisesRegex(WosFatalError, "plan includes"):
            fetch_wos_citations("10.1000/example", "secret")

    @patch("wos_api.urllib.request.urlopen")
    def test_quota_failure_stops_and_redacts_key(self, urlopen) -> None:
        urlopen.side_effect = urllib.error.HTTPError(
            "https://example.test", 429, "quota", {}, io.BytesIO(b"secret")
        )
        with self.assertRaises(WosFatalError) as raised:
            fetch_wos_citations("10.1000/example", "secret")
        self.assertNotIn("secret", str(raised.exception))

    def test_legacy_thursday_option_uses_age_schedule(self) -> None:
        from datetime import date
        args = SimpleNamespace(limit=None, source="wos", force=False, write=False,
                               wos_key_file=None, wos_thursday_schedule=True)
        publications = [{"doi": "10.1000/a", "year": 2025}, {"doi": "10.1000/b", "year": 2025}]
        metrics = {
            "10.1000/a": {"wos": 1, "wos_as_of": "2026-12-09"},
            "10.1000/b": {"wos": 1, "wos_as_of": "2026-12-04"},
        }
        with (
            patch.object(updater, "date") as clock,
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_wos_citations", return_value=(2, "https://example.test/record")) as fetch,
            self.assertLogs(updater.LOGGER, level="WARNING") as logs,
        ):
            clock.today.return_value = date(2026, 12, 11)
            clock.fromisoformat.side_effect = date.fromisoformat
            self.assertEqual(updater.run_update(args), 0)
        fetch.assert_called_once_with("10.1000/b", "secret")
        self.assertIn("deprecated", "\n".join(logs.output))

    def test_wos_change_summary_includes_only_changed_and_new_counts(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=True, write=True,
                               wos_key_file=None, wos_thursday_schedule=False)
        publications = [{"doi": f"10.1000/{name}", "year": 2025}
                        for name in ("changed", "same", "new", "failed")]
        metrics = {
            "10.1000/changed": {"wos": 1},
            "10.1000/same": {"wos": 2},
        }
        with (
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value=metrics),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "save_metrics"),
            patch.object(updater.time, "sleep"),
            patch.object(updater, "fetch_wos_citations", side_effect=[
                (3, "url"), (2, "url"), (0, "url"), RuntimeError("not found"),
            ]),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 1)
        summary = "\n".join(logs.output).split("WoS citation changes:")[1]
        self.assertIn("10.1000/changed: 1 -> 3", summary)
        self.assertIn("10.1000/new: None -> 0", summary)
        self.assertNotIn("10.1000/same", summary)
        self.assertNotIn("10.1000/failed", summary)
        self.assertIn("2", summary.splitlines()[0])

    def test_mercero_wos_dry_run_reports_first_count_without_saving(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=True, write=False,
                               wos_key_file=None, wos_thursday_schedule=False)
        publication = {"doi": "10.1000/a", "year": 2025, "title": "A study",
                       "authors": ["J.M. Mercero"]}
        with (
            patch.object(updater, "load_publications", return_value=[publication]),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value={}),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_wos_citations", return_value=(0, "url")),
            patch.object(updater, "save_metrics") as save,
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 0)
        self.assertIn(
            "Jose M. Mercero citation change (dry run): wos | 10.1000/a | A study | None -> 0",
            "\n".join(logs.output),
        )
        save.assert_not_called()

    def test_mercero_wos_change_uses_count_before_in_place_update(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=True, write=True,
                               wos_key_file=None, wos_thursday_schedule=False)
        publication = {"doi": "10.1000/a", "year": 2025, "title": "A study",
                       "authors": ["J. M. Mercero"]}
        with (
            patch.object(updater, "load_publications", return_value=[publication]),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value={"10.1000/a": {"wos": 3}}),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_wos_citations", return_value=(5, "url")),
            patch.object(updater, "save_metrics") as save,
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 0)
        self.assertIn(
            "Jose M. Mercero citation change: wos | 10.1000/a | A study | 3 -> 5",
            "\n".join(logs.output),
        )
        save.assert_called_once()

    def test_wos_summary_when_nothing_is_due(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=False, write=False,
                               wos_key_file=None, wos_thursday_schedule=True)
        with (
            patch.object(updater, "load_publications", return_value=[]),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value={}),
            self.assertLogs(updater.LOGGER, level="INFO") as logs,
        ):
            self.assertEqual(updater.run_update(args), 0)
        self.assertIn("WoS citation changes: 0", "\n".join(logs.output))

    @patch("wos_api.urllib.request.urlopen")
    def test_explicit_uid_uses_document_lookup_and_checks_identifier(self, urlopen) -> None:
        record = json.loads(self.response(12).read())["hits"][0]
        record["identifiers"] = {}
        urlopen.return_value = io.BytesIO(json.dumps(record).encode())
        self.assertEqual(fetch_wos_citations("10.1000/example", "secret", "WOS:000123")[0], 12)
        self.assertTrue(urlopen.call_args.args[0].full_url.endswith("/WOS%3A000123"))
        urlopen.return_value = io.BytesIO(json.dumps(record).encode())
        with self.assertRaisesRegex(RuntimeError, "different record"):
            fetch_wos_citations("10.1000/example", "secret", "WOS:000999")

    def test_preprints_and_excluded_abstract_are_not_queried(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=True, write=False, wos_key_file=None, wos_thursday_schedule=False)
        publications = [
            {"doi": "10.1101/2022.04.18.487732", "year": 2022},
            {"doi": "10.26434/chemrxiv.test", "year": 2023},
            {"doi": "10.48550/arxiv.1234", "year": 2023},
            {"doi": "10.1000/meeting", "year": 2023, "citation_updates_excluded": True},
            {"doi": "10.1000/article", "year": 2023},
        ]
        with (
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value={}),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_wos_citations", return_value=(1, "https://example.test/record")) as fetch,
        ):
            self.assertEqual(updater.run_update(args), 0)
        fetch.assert_called_once_with("10.1000/article", "secret")

    def test_journal_article_from_preprint_publisher_is_not_excluded(self) -> None:
        self.assertFalse(updater.is_wos_preprint({"doi": "10.1101/gad.123456", "journal": "Genes & Development"}))

    def test_updater_uses_curated_identifier_when_refreshing(self) -> None:
        args = SimpleNamespace(limit=None, source="wos", force=True, write=False, wos_key_file=None, wos_thursday_schedule=False)
        with (
            patch.object(updater, "load_publications", return_value=[{"doi": "10.1000/a", "year": 2000}]),
            patch.object(updater, "load_links", return_value={}),
            patch.object(updater, "load_citation_metrics", return_value={"10.1000/a": {"wos_uid": "WOS:000123"}}),
            patch.object(updater, "get_keychain_api_key", return_value="secret"),
            patch.object(updater, "fetch_wos_citations", return_value=(2, "https://example.test/record")) as fetch,
        ):
            self.assertEqual(updater.run_update(args), 0)
        fetch.assert_called_once_with("10.1000/a", "secret", "WOS:000123")

    def test_excluded_publication_is_skipped_for_other_sources(self) -> None:
        args = SimpleNamespace(limit=None, source="openalex", force=True, write=False, wos_thursday_schedule=False)
        publications = [{"doi": "10.1000/meeting", "year": 2023, "citation_updates_excluded": True}]
        with (
            patch.object(updater, "load_publications", return_value=publications),
            patch.object(updater, "load_links", return_value={"10.1000/meeting": {"openalex": "link"}}),
            patch.object(updater, "load_citation_metrics", return_value={}),
            patch.object(updater, "resolve_openalex_records") as fetch,
        ):
            self.assertEqual(updater.run_update(args), 0)
        fetch.assert_not_called()

    def test_updater_processes_unlinked_dois_and_stops_on_fatal_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metrics.yaml"
            args = SimpleNamespace(limit=None, source="wos", force=False, write=True, wos_key_file=None, wos_thursday_schedule=False)
            publications = [
                {"doi": "10.1000/a", "year": 2000},
                {"doi": "10.1000/b", "year": 2025},
                {"doi": "10.1000/c", "year": 2025},
            ]
            with (
                patch.object(updater, "load_publications", return_value=publications),
                patch.object(updater, "load_links", return_value={}),
                patch.object(updater, "load_citation_metrics", return_value={}),
                patch.object(updater, "get_keychain_api_key", return_value="secret"),
                patch.object(updater, "METRICS_FILE", path),
                patch.object(updater.time, "sleep"),
                patch.object(updater, "fetch_wos_citations", side_effect=[
                    (0, "https://www.webofscience.com/wos/woscc/full-record/WOS:000123"),
                    WosFatalError("quota exceeded"),
                ]) as fetch,
            ):
                self.assertEqual(updater.run_update(args), 1)
            result = yaml.safe_load(path.read_text())["metrics"]
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(result["10.1000/a"]["wos"], 0)
            self.assertIn("wos_as_of", result["10.1000/a"])
            self.assertNotIn("10.1000/b", result)

    def test_partial_results_survive_an_interrupted_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metrics.yaml"
            args = SimpleNamespace(limit=None, source="wos", force=False, write=True, wos_key_file=None, wos_thursday_schedule=False)
            publications = [{"doi": f"10.1000/{i:02}", "year": 2025} for i in range(26)]
            responses = [(i, f"https://www.webofscience.com/wos/woscc/full-record/WOS:{i}")
                         for i in range(25)] + [KeyboardInterrupt()]
            with (
                patch.object(updater, "load_publications", return_value=publications),
                patch.object(updater, "load_links", return_value={}),
                patch.object(updater, "load_citation_metrics", return_value={}),
                patch.object(updater, "get_keychain_api_key", return_value="secret"),
                patch.object(updater, "METRICS_FILE", path),
                patch.object(updater.time, "sleep"),
                patch.object(updater, "fetch_wos_citations", side_effect=responses),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    updater.run_update(args)
            self.assertEqual(len(yaml.safe_load(path.read_text())["metrics"]), 25)

    def test_key_storage_is_private_and_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wos.key"
            with patch.object(store_wos_key, "KEY_PATH", path), patch.object(
                store_wos_key.getpass, "getpass", return_value="example-key"
            ):
                self.assertEqual(store_wos_key.main(), 0)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(store_wos_key.main(), 1)
                self.assertEqual(path.read_text().strip(), "example-key")

    @unittest.skipUnless(shutil.which("hugo"), "Hugo is required to test the template")
    def test_template_displays_zero_wos_count_and_record_link(self) -> None:
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site / "layouts" / "partials").mkdir(parents=True)
            (site / "data" / "publications").mkdir(parents=True)
            (site / "i18n").mkdir()
            shutil.copy(root / "i18n" / "en.yaml", site / "i18n")
            (site / "hugo.toml").write_text('baseURL = "https://example.test/"\n', encoding="utf-8")
            (site / "layouts" / "index.html").write_text(
                '{{ partial "publication-citation-metrics.html" (dict "doi" "10.1000/example") }}',
                encoding="utf-8",
            )
            shutil.copy(
                root / "layouts" / "partials" / "publication-citation-metrics.html",
                site / "layouts" / "partials",
            )
            (site / "data" / "publications" / "citation_metrics.yaml").write_text(
                yaml.safe_dump({"metrics": {"10.1000/example": {
                    "wos": 0, "wos_as_of": "2026-12-09",
                    "wos_url": "https://www.webofscience.com/wos/woscc/full-record/WOS:000123",
                }}}), encoding="utf-8",
            )
            subprocess.run(["hugo", "--source", str(site), "--quiet"], check=True, capture_output=True)
            html = (site / "public" / "index.html").read_text(encoding="utf-8")
            self.assertIn('alt="Web of Science"', html)
            self.assertIn("Times cited", html)
            self.assertIn('Web of Science: 0 citations', html)
            self.assertIn("WOS:000123", html)
            self.assertIn("as of 2026-12-09", html)


if __name__ == "__main__":
    unittest.main()
