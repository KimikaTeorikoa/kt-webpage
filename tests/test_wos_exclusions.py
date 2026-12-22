import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_citation_metrics as updater


class WosExclusionTests(unittest.TestCase):
    def test_exclusion_only_skips_wos(self):
        publication = {
            "doi": "10.1000/example", "year": 2018, "wos_updates_excluded": True,
        }
        links = {"10.1000/example": {"openalex": "https://example.test/work"}}
        with (
            patch.object(updater, "load_publications", return_value=[publication]),
            patch.object(updater, "load_links", return_value=links),
            patch.object(updater, "load_citation_metrics", return_value={}),
            patch.object(updater, "fetch_wos_citations") as wos,
            patch.object(updater, "resolve_openalex_records", return_value=(
                {"10.1000/example": {"citations": 11}}, [],
            )) as openalex,
        ):
            args = SimpleNamespace(limit=None, source="wos", force=True, write=False,
                                   wos_thursday_schedule=False, wos_key_file=None)
            self.assertEqual(updater.run_update(args), 0)
            wos.assert_not_called()
            args.source = "openalex"
            self.assertEqual(updater.run_update(args), 0)
            openalex.assert_called_once_with(["10.1000/example"])


if __name__ == "__main__":
    unittest.main()
