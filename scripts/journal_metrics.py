"""Load the journal metrics registry stored in Hugo data files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
JOURNAL_METRICS_DIR = ROOT / "data" / "journal_metrics"


def load_journal_registry() -> dict[str, Any]:
    journals: dict[str, Any] = {}
    files = sorted(JOURNAL_METRICS_DIR.glob("*.yaml"))
    if not files:
        raise ValueError(f"{JOURNAL_METRICS_DIR}: no journal metrics YAML files found")

    for path in files:
        try:
            payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as error:
            raise ValueError(f"{path}: invalid YAML: {error}") from error
        if not isinstance(payload, dict):
            raise ValueError(f"{path}: top-level value must be a mapping")
        part = payload.get("journals")
        if not isinstance(part, dict):
            raise ValueError(f"{path}: journals must be a mapping")

        duplicates = journals.keys() & part.keys()
        if duplicates:
            duplicate_ids = ", ".join(sorted(str(journal_id) for journal_id in duplicates))
            raise ValueError(f"{path}: duplicate journal ID(s): {duplicate_ids}")
        journals.update(part)

    return {"journals": journals}
