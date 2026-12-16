from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_preprint


class PublishPreprintTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.data_dir = Path(self.directory.name)
        self.enterContext(patch.object(publish_preprint, "DATA_DIR", self.data_dir))
        self.submitted = self.data_dir / "submissions" / "submitted.yaml"
        self.submitted.parent.mkdir()
        self.enterContext(patch.object(publish_preprint, "SUBMITTED_FILE", self.submitted))
        self.openalex = self.enterContext(patch.object(publish_preprint, "fetch_openalex_open_access", return_value=None))
        self.entry = {
            "id": "test-preprint", "type": "misc", "title": "Test article", "year": 2026,
            "authors": ["A. Author"], "groups": ["noft"], "tags": ["NOFT-KT"],
            "journal": "arXiv:1234", "url": "https://arxiv.org/abs/1234",
            "open_access": True, "citation_metrics": {"openalex": 4},
        }
        self.source = self.data_dir / "2026.yaml"
        self.source.write_text(publish_preprint.dump({"items": [self.entry]}), encoding="utf-8")

    def run_update(self, answers: list[str]) -> int:
        with patch("builtins.input", side_effect=answers):
            return publish_preprint.main(["test-preprint"])

    def test_without_doi_retains_repository_and_data(self) -> None:
        answers = ["", "", "Journal Example", "", "12", "3", "100-105",
                   "https://journal.example/article", "n", "y"]
        self.assertEqual(self.run_update(answers), 0)
        item = yaml.safe_load(self.source.read_text())["items"][0]
        self.assertEqual(item["repository_url"], self.entry["url"])
        self.assertEqual(item["url"], "https://journal.example/article")
        self.assertNotIn("doi", item)
        self.assertEqual((item["type"], item["journal"], item["volume"], item["issue"], item["pages"]),
                         ("article", "Journal Example", "12", "3", "100-105"))
        self.assertFalse(item["open_access"])
        for key in ("id", "authors", "groups", "tags", "citation_metrics"):
            self.assertEqual(item[key], self.entry[key])

    def test_year_change_with_doi_and_cancel(self) -> None:
        answers = ["", "https://doi.org/10.1234/abc", "", "n"]
        original = self.source.read_text()
        record = {"DOI": "10.1234/abc", "title": ["Test article"], "container-title": ["Journal Example"],
                  "published-online": {"date-parts": [[2027]]}, "volume": "12", "issue": "3", "page": "42-50"}
        with patch.object(publish_preprint, "fetch_crossref_record", return_value=record):
            self.assertEqual(self.run_update(answers), 0)
            self.assertEqual(self.source.read_text(), original)
            self.assertFalse((self.data_dir / "2027.yaml").exists())
            answers[-1] = "y"
            self.assertEqual(self.run_update(answers), 0)
        self.assertEqual(yaml.safe_load(self.source.read_text())["items"], [])
        item = yaml.safe_load((self.data_dir / "2027.yaml").read_text())["items"][0]
        self.assertEqual((item["year"], item["doi"]), (2027, "10.1234/abc"))
        self.assertEqual((item["journal"], item["volume"], item["issue"], item["pages"]),
                         ("Journal Example", "12", "3", "42-50"))
        self.assertEqual(item["repository_url"], self.entry["url"])

    def test_no_doi_requires_valid_url_and_duplicate_doi_is_rejected(self) -> None:
        answers = ["", "", "Journal", "", "", "", "", "", "not-a-url",
                   "https://example.org/article", "", "y"]
        self.assertEqual(self.run_update(answers), 0)
        self.source.write_text(publish_preprint.dump({"items": [self.entry]}))
        other = {"items": [{"id": "other", "doi": "10.1234/abc"}]}
        (self.data_dir / "2025.yaml").write_text(publish_preprint.dump(other))
        before = self.source.read_text()
        answers = ["", "10.1234/ABC"]
        self.assertEqual(self.run_update(answers), 1)
        self.assertEqual(self.source.read_text(), before)

    def test_failed_move_restores_existing_target(self) -> None:
        target = self.data_dir / "2027.yaml"
        target.write_text("items: []\n")
        original_write = publish_preprint.atomic_write

        def fail_source(path: Path, text: str) -> None:
            if path == self.source:
                raise OSError("write failed")
            original_write(path, text)

        with patch.object(publish_preprint, "atomic_write", side_effect=fail_source):
            answers = ["", "", "Journal", "2027", "", "", "",
                       "https://example.org/article", "", "y"]
            self.assertEqual(self.run_update(answers), 1)
        self.assertEqual(target.read_text(), "items: []\n")
        self.assertEqual(yaml.safe_load(self.source.read_text())["items"], [self.entry])

    def test_preprint_doi_is_preserved_as_repository_link(self) -> None:
        self.entry.pop("url")
        self.entry["doi"] = "10.48550/arXiv.1234"
        self.source.write_text(publish_preprint.dump({"items": [self.entry]}))
        answers = ["", "", "Journal", "", "", "", "", "https://example.org/article", "", "y"]
        self.assertEqual(self.run_update(answers), 0)
        item = yaml.safe_load(self.source.read_text())["items"][0]
        self.assertNotIn("doi", item)
        self.assertEqual(item["repository_url"], "https://doi.org/10.48550/arXiv.1234")

    def test_title_search_selects_submission_and_moves_it_to_year(self) -> None:
        submitted = {
            "id": "submitted-1", "status": "submitted", "title": "Tést Article: second",
            "authors": ["B. Author"], "date": "2026-01-01", "profile_ids": ["member-1"],
            "tags": ["NOFT-KT"], "doi": "10.26434/chemrxiv.123",
        }
        self.submitted.write_text(publish_preprint.dump({"items": [submitted]}))
        published = {"id": "published", "type": "article", "title": "Test article",
                     "authors": ["C. Author"], "year": 2025, "journal": "Journal"}
        (self.data_dir / "2025.yaml").write_text(publish_preprint.dump({"items": [published]}))
        answers = ["missing", "TEST ARTICLE", "3", "2", "", "", "Journal", "2027",
                   "2", "", "3", "https://example.org/article", "", "y"]
        output = StringIO()
        with patch("builtins.input", side_effect=answers), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(publish_preprint.main([]), 0)
        self.assertIn("No unpublished publications matched", output.getvalue())
        self.assertIn("Enter a number from 0 to 2", output.getvalue())
        self.assertNotIn("C. Author", output.getvalue())
        self.assertEqual(yaml.safe_load(self.submitted.read_text())["items"], [])
        item = yaml.safe_load((self.data_dir / "2027.yaml").read_text())["items"][0]
        self.assertEqual(item["id"], "submitted-1")
        self.assertEqual(item["profile_ids"], ["member-1"])
        self.assertEqual(item["groups"], ["noft"])
        self.assertEqual(item["tags"], ["NOFT-KT"])
        self.assertEqual(item["repository_url"], "https://doi.org/10.26434/chemrxiv.123")
        self.assertNotIn("status", item)
        self.assertEqual(yaml.safe_load(self.source.read_text())["items"], [self.entry])

    def test_title_search_allows_retry_and_cancellation(self) -> None:
        before = self.source.read_text()
        with patch("builtins.input", side_effect=["test article", "0", "0"]):
            self.assertEqual(publish_preprint.main([]), 0)
        self.assertEqual(self.source.read_text(), before)

    def test_doi_lookup_requests_missing_fields_and_never_uses_creation_year(self) -> None:
        record = {"title": ["Test article"], "created": {"date-parts": [[2024]]}, "article-number": "e123"}
        answers = ["", "10.1234/example", "Journal", "2027", "12", "", "", "y"]
        with patch.object(publish_preprint, "fetch_crossref_record", return_value=record):
            self.assertEqual(self.run_update(answers), 0)
        item = yaml.safe_load((self.data_dir / "2027.yaml").read_text())["items"][0]
        self.assertEqual((item["year"], item["journal"], item["volume"], item["pages"]),
                         (2027, "Journal", "12", "e123"))

    def test_doi_lookup_error_or_unconfirmed_title_never_writes(self) -> None:
        original = self.source.read_text()
        with patch.object(publish_preprint, "fetch_crossref_record", side_effect=OSError("offline")):
            self.assertEqual(self.run_update(["", "10.1234/example"]), 1)
        record = {"title": ["Different article"], "container-title": ["Journal"]}
        with patch.object(publish_preprint, "fetch_crossref_record", return_value=record):
            self.assertEqual(self.run_update(["", "10.1234/example", "n"]), 0)
        self.assertEqual(self.source.read_text(), original)

    def test_doi_uses_openalex_status_without_prompt(self) -> None:
        self.openalex.return_value = False
        record = {"title": ["Test article"], "container-title": ["Journal"],
                  "issued": {"date-parts": [[2026]]}, "volume": "5", "issue": "1", "page": "42"}
        with patch.object(publish_preprint, "fetch_crossref_record", return_value=record):
            self.assertEqual(self.run_update(["", "10.1234/example", "y"]), 0)
        item = yaml.safe_load(self.source.read_text())["items"][0]
        self.assertFalse(item["open_access"])


@unittest.skipUnless(shutil.which("hugo"), "Hugo is required for rendering tests")
class PublicationRenderingTests(unittest.TestCase):
    def test_no_doi_journal_and_repository_links_on_all_views(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(ROOT / "layouts" / "partials", root / "layouts" / "partials")
            (root / "layouts" / "shortcodes").mkdir(parents=True)
            for name in ("publication_directory", "research_line_publications"):
                shutil.copy(ROOT / "layouts" / "shortcodes" / f"{name}.html", root / "layouts" / "shortcodes")
            (root / "layouts" / "shortcodes" / "member.html").write_text(
                '{{ partial "member-publications-block.html" (dict "member" .Page) }}'
            )
            (root / "layouts" / "shortcodes" / "member_filtered.html").write_text(
                '{{ partial "member-publications-block.html" (dict "member" .Page '
                '"section_id" "all-publications" "filters" true) }}'
            )
            (root / "layouts" / "_default").mkdir()
            (root / "layouts" / "_default" / "single.html").write_text("{{ .Content }}")
            (root / "hugo.toml").write_text('baseURL = "https://example.org/"\n')
            content = root / "content"
            content.mkdir()
            for name, shortcode in (("directory", "publication_directory"),
                                    ("research", 'research_line_publications tag="NOFT-KT"'),
                                    ("member", "member"), ("member_filtered", "member_filtered")):
                metadata = "title: Other Name\nid: member" if name.startswith("member") else "title: A. Author"
                (content / f"{name}.md").write_text(f'---\n{metadata}\n---\n{{{{< {shortcode} >}}}}\n')
            years = root / "data" / "publications" / "years"
            years.mkdir(parents=True)
            entry = {
                "id": "test", "type": "article", "title": "Test article", "year": 2026,
                "authors": ["A. Author"], "groups": ["noft"], "tags": ["NOFT-KT"],
                "journal": "Journal Example", "url": "https://journal.example/article",
                "repository_url": "https://arxiv.org/abs/1234", "volume": "12",
                "issue": "3", "pages": "100-105", "citation_metrics": {"openalex": 4, "scopus": 0},
                "profile_ids": ["member"], "open_access": True,
            }
            (years / "2026.yaml").write_text(publish_preprint.dump({"items": [entry]}))
            for name, data in (("citation_links", {"links": {}}), ("citation_metrics", {"metrics": {}})):
                (years.parent / f"{name}.yaml").write_text(publish_preprint.dump(data))
            metrics = root / "data" / "journal_metrics"
            metrics.mkdir()
            (metrics / "part_01.yaml").write_text(publish_preprint.dump({"journals": {
                "example": {"title": "Journal Example", "years": {"2026": {
                    "best": {"quartile": "Q1", "source": "sjr"}
                }}}
            }}))
            result = subprocess.run(["hugo", "--source", str(root)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            filtered = (root / "public" / "member_filtered" / "index.html").read_text()
            self.assertIn('data-member-publication data-year="2026"', filtered)
            self.assertIn('data-publication-best-quartile="Q1"', filtered)
            self.assertIn('data-citation-source="scopus" data-citation-count="0"', filtered)
            self.assertIn('value="wos">Citations: Web of Science', filtered)
            self.assertNotIn('id="all-publications-year"', (root / "public" / "member" / "index.html").read_text())
            for name in ("directory", "research", "member"):
                html = (root / "public" / name / "index.html").read_text()
                with self.subTest(view=name):
                    self.assertIn('href="https://journal.example/article" target="_blank" rel="noopener">Test article</a>', html)
                    self.assertIn('href="https://arxiv.org/abs/1234"', html)
                    self.assertIn("Journal Example</em>, <strong>2026</strong>, 12(3), 100-105", html)
                    citation = re.search(r'<p class="publication-entry__citation">(.*?)</p>', html, re.DOTALL)
                    self.assertIsNotNone(citation)
                    self.assertRegex(citation.group(1), r'(?s)Open access.*Preprint in arXiv')
                    for expected in ("2026", "12", "(3)", "100-105", "Times cited", "Q1", "NOFT-KT"):
                        self.assertIn(expected, html)
                    self.assertNotIn("publication-entry__title--preprint", html)

            for url, label in (
                ("https://doi.org/10.48550/arXiv.1234", "Preprint in arXiv"),
                ("https://chemrxiv.org/engage/chemrxiv/article-details/123", "Preprint in ChemRxiv"),
                ("https://doi.org/10.26434/chemrxiv.123", "Preprint in ChemRxiv"),
                ("https://www.biorxiv.org/content/123", "Preprint in bioRxiv"),
                ("https://www.medrxiv.org/content/123", "Preprint in medRxiv"),
                ("https://doi.org/10.1101/123", "Preprint in bioRxiv / medRxiv"),
                ("https://arxiv.org.example.org/123", "Repository"),
            ):
                entry["repository_url"] = url
                (years / "2026.yaml").write_text(publish_preprint.dump({"items": [entry]}))
                result = subprocess.run(["hugo", "--source", str(root)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                for name in ("directory", "research", "member"):
                    html = (root / "public" / name / "index.html").read_text()
                    with self.subTest(view=name, repository=url):
                        citation = re.search(r'<p class="publication-entry__citation">(.*?)</p>', html, re.DOTALL)
                        self.assertIsNotNone(citation)
                        self.assertIn(f'href="{url}"', citation.group(1))
                        self.assertIn(f">{label}</a>", citation.group(1))

            entry["doi"] = "10.1234/example"
            entry.pop("repository_url")
            (years / "2026.yaml").write_text(publish_preprint.dump({"items": [entry]}))
            result = subprocess.run(["hugo", "--source", str(root)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("directory", "research", "member"):
                html = (root / "public" / name / "index.html").read_text()
                with self.subTest(view=name, doi=True):
                    self.assertIn('href="https://doi.org/10.1234/example" target="_blank" rel="noopener">Test article</a>', html)
                    self.assertNotIn("publication-entry__repository", html)


if __name__ == "__main__":
    unittest.main()
