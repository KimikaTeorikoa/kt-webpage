from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from scopus_api import fetch_citation_count


class ScopusApiClientTests(unittest.TestCase):
    def test_fetches_count_for_matching_doi(self) -> None:
        doi = "10.1007/s00214-021-02775-4"
        response = io.BytesIO(
            json.dumps(
                {
                    "search-results": {
                        "entry": [
                            {"prism:doi": doi, "citedby-count": "11"},
                        ]
                    }
                }
            ).encode()
        )
        with patch("urllib.request.urlopen", return_value=response) as urlopen:
            self.assertEqual(fetch_citation_count(doi, "test-key"), 11)

        request = urlopen.call_args.args[0]
        headers = {key.lower(): value for key, value in request.headers.items()}
        self.assertEqual(headers["x-els-apikey"], "test-key")
        self.assertIn("citedby-count", request.full_url)

    def test_redacts_api_key_from_http_error_details(self) -> None:
        api_key = "private-test-key"
        error = HTTPError(
            "https://api.elsevier.com",
            403,
            "Forbidden",
            {},
            io.BytesIO(f"Rejected key: {api_key}".encode()),
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                fetch_citation_count("10.1007/s00214-021-02775-4", api_key)
        self.assertNotIn(api_key, str(raised.exception))
        self.assertIn("[REDACTED]", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
