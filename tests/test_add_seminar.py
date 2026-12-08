from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import add_seminar


class SeminarPublicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.data_path = root / "data" / "seminars.yaml"
        self.data_path.parent.mkdir()
        self.data_path.write_text(
            "next:\n  entries: []\n\nitems:\n  - year: 2026\n    entries: []\n",
            encoding="utf-8",
        )
        self.enterContext(patch.object(add_seminar, "ROOT", root))
        self.enterContext(patch.object(add_seminar, "DATA_PATH", self.data_path))
        self.enterContext(patch.object(add_seminar, "ensure_generated_paths_clean"))
        self.review = self.enterContext(patch.object(add_seminar, "review_and_commit", return_value=True))
        self.confirm = self.enterContext(patch.object(add_seminar, "ask_yes_no", return_value=True))
        self.run = self.enterContext(patch.object(add_seminar.subprocess, "run"))

    def add_entry(self, *args: str) -> int:
        answers = ["18.12.2026", "10:00", "DIPC", "Seminar title", "Researcher"]
        with patch("builtins.input", side_effect=answers):
            return add_seminar.main(["--today", "2026-12-08", *args])

    def test_saving_seminar_offers_and_runs_publication(self) -> None:
        self.assertEqual(self.add_entry(), 0)
        self.assertIn("Seminar title", self.data_path.read_text(encoding="utf-8"))
        self.review.assert_called_once()
        self.confirm.assert_called_once()
        self.run.assert_called_once_with(["make", "deploy-seminars"], cwd=add_seminar.ROOT, check=True)

    def test_dry_run_never_publishes_or_writes(self) -> None:
        original = self.data_path.read_text(encoding="utf-8")
        self.assertEqual(self.add_entry("--dry-run"), 0)
        self.assertEqual(self.data_path.read_text(encoding="utf-8"), original)
        self.confirm.assert_not_called()
        self.run.assert_not_called()

    def test_publish_only_does_not_change_data_and_can_be_declined(self) -> None:
        original = self.data_path.read_text(encoding="utf-8")
        self.confirm.return_value = False
        self.assertEqual(add_seminar.main(["--publish-only"]), 0)
        self.assertEqual(self.data_path.read_text(encoding="utf-8"), original)
        self.review.assert_not_called()
        self.run.assert_not_called()

    def test_failed_publication_returns_error_without_discarding_seminar(self) -> None:
        self.run.side_effect = subprocess.CalledProcessError(1, ["make", "deploy-seminars"])
        self.assertEqual(self.add_entry(), 1)
        self.assertIn("Seminar title", self.data_path.read_text(encoding="utf-8"))

    def test_failed_review_does_not_publish(self) -> None:
        self.review.return_value = False
        self.assertEqual(self.add_entry(), 1)
        self.confirm.assert_not_called()
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
