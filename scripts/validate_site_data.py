#!/usr/bin/env python3
"""Validate structured site data and references to canonical group keys."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

from group_metadata import CONTENT_DIR, ROOT, load_front_matter, load_groups
from journal_metrics import JOURNAL_METRICS_DIR, load_journal_registry


DATA_DIR = ROOT / "data"
PEOPLE_DIR = CONTENT_DIR / "people"
PUBLICATION_DIR = DATA_DIR / "publications" / "years"
QUARTILES = {"Q1", "Q2", "Q3", "Q4"}
JOURNAL_METRIC_SOURCES = {"sjr", "jcr", "citescore"}


def validate_yaml_files() -> list[str]:
    errors: list[str] = []
    for path in sorted(DATA_DIR.rglob("*.yaml")):
        try:
            yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            errors.append(f"{path}: invalid YAML: {error}")
    return errors


def validate_group_references() -> list[str]:
    errors: list[str] = []
    groups = load_groups()
    known_group_keys = set(groups)

    for path in sorted(PEOPLE_DIR.glob("*.md")):
        metadata = load_front_matter(path)
        member_groups = metadata.get("groups", [])
        if not isinstance(member_groups, list):
            errors.append(f"{path}: groups must be a list")
            continue
        unknown = sorted(str(group) for group in member_groups if str(group) not in known_group_keys)
        if unknown:
            errors.append(f"{path}: unknown group key(s): {', '.join(unknown)}")

    for path in sorted(PUBLICATION_DIR.glob("*.yaml")):
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        items = payload.get("items", [])
        if not isinstance(items, list):
            errors.append(f"{path}: items must be a list")
            continue
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                errors.append(f"{path}: item {index} must be a mapping")
                continue
            item_groups = item.get("groups", [])
            if item_groups is None:
                continue
            if not isinstance(item_groups, list):
                errors.append(f"{path}: item {index} groups must be a list")
                continue
            unknown = sorted(str(group) for group in item_groups if str(group) not in known_group_keys)
            if unknown:
                errors.append(
                    f"{path}: item {index} has unknown group key(s): {', '.join(unknown)}"
                )
    return errors


def validate_journal_metrics() -> list[str]:
    errors: list[str] = []
    try:
        journals = load_journal_registry()["journals"]
    except (OSError, ValueError) as error:
        return [str(error)]

    issn_owners: dict[str, str] = {}
    for journal_id, journal in journals.items():
        if not isinstance(journal, dict):
            errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} must be a mapping")
            continue
        if not isinstance(journal.get("title"), str) or not journal["title"].strip():
            errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} needs a title")

        for field in ("issns", "aliases"):
            values = journal.get(field, [])
            if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} {field} must be a list of strings")
                continue
            if field == "issns":
                for issn in values:
                    normalized_issn = re.sub(r"[^0-9X]", "", issn.upper())
                    if len(normalized_issn) != 8:
                        errors.append(
                            f"{JOURNAL_METRICS_DIR}: journal {journal_id} has invalid ISSN {issn}"
                        )
                    owner = issn_owners.get(normalized_issn)
                    if owner and owner != journal_id:
                        errors.append(
                            f"{JOURNAL_METRICS_DIR}: ISSN {issn} is shared by {owner} and {journal_id}"
                        )
                    issn_owners[normalized_issn] = str(journal_id)

        source_urls = journal.get("source_urls", {})
        if not isinstance(source_urls, dict):
            errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} source_urls must be a mapping")
        else:
            for source_id, url in source_urls.items():
                if source_id not in JOURNAL_METRIC_SOURCES:
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} has unknown source URL {source_id}"
                    )
                if not isinstance(url, str) or not url.startswith("https://"):
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} source URL for {source_id} must be HTTPS"
                    )

        years = journal.get("years", {})
        if not isinstance(years, dict):
            errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} years must be a mapping")
            continue
        for year, year_metrics in years.items():
            if not re.fullmatch(r"\d{4}", str(year)):
                errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} has invalid year {year}")
            if not isinstance(year_metrics, dict):
                errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} must be a mapping")
                continue

            sources = year_metrics.get("sources", {})
            if not isinstance(sources, dict):
                errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} sources must be a mapping")
                continue
            for source_id, source_metrics in sources.items():
                if source_id not in JOURNAL_METRIC_SOURCES:
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} has unknown source {source_id}"
                    )
                if not isinstance(source_metrics, dict):
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} must be a mapping"
                    )
                    continue
                status = source_metrics.get("status")
                if status is not None and status != "N/A":
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} has invalid status"
                    )
                as_of = source_metrics.get("as_of")
                if as_of is not None and (
                    not isinstance(as_of, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of)
                ):
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} has invalid as_of date"
                    )
                categories = source_metrics.get("categories", [])
                if not isinstance(categories, list):
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} categories must be a list"
                    )
                    continue
                if status == "N/A" and categories:
                    errors.append(
                        f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} cannot have categories when status is N/A"
                    )
                for category in categories:
                    if not isinstance(category, dict):
                        errors.append(
                            f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} category must be a mapping"
                        )
                        continue
                    if not isinstance(category.get("name"), str) or not category["name"].strip():
                        errors.append(
                            f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} category needs a name"
                        )
                    if category.get("quartile") not in QUARTILES:
                        errors.append(
                            f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} category has invalid quartile"
                        )
                    percentile = category.get("percentile")
                    if percentile is not None:
                        if isinstance(percentile, bool) or not isinstance(percentile, int) or not 0 <= percentile <= 100:
                            errors.append(
                                f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} category has invalid percentile"
                            )
                        else:
                            expected_quartile = (
                                "Q1" if percentile >= 75 else
                                "Q2" if percentile >= 50 else
                                "Q3" if percentile >= 25 else
                                "Q4"
                            )
                            if category.get("quartile") != expected_quartile:
                                errors.append(
                                    f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} source {source_id} category quartile does not match percentile"
                                )

            best = year_metrics.get("best")
            if best is not None:
                if not isinstance(best, dict):
                    errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} best must be a mapping")
                else:
                    if best.get("quartile") not in QUARTILES:
                        errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} best has invalid quartile")
                    if not isinstance(best.get("category"), str) or not best["category"].strip():
                        errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} best needs a category")
                    if best.get("source") not in JOURNAL_METRIC_SOURCES:
                        errors.append(f"{JOURNAL_METRICS_DIR}: journal {journal_id} year {year} best has invalid source")

    known_journal_ids = set(journals)
    for path in sorted(PUBLICATION_DIR.glob("*.yaml")):
        publication_data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for index, item in enumerate(publication_data.get("items", []), start=1):
            if not isinstance(item, dict):
                continue
            journal_id = item.get("journal_id")
            if journal_id and journal_id not in known_journal_ids:
                errors.append(f"{path}: item {index} has unknown journal_id {journal_id}")
    return errors


def main() -> int:
    errors = [*validate_yaml_files(), *validate_group_references(), *validate_journal_metrics()]
    if errors:
        print("Site-data validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("Site-data validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
