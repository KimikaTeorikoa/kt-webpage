#!/usr/bin/env python3
"""Update a preprint or submitted record with its published article metadata."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

import yaml

from add_publication import (
    extract_authors,
    extract_issue,
    extract_journal,
    extract_pages,
    extract_title,
    extract_volume,
    extract_year,
    fetch_crossref_record,
    fetch_openalex_open_access,
)
from add_submitted_publication import looks_like_doi, normalize_doi
from group_metadata import group_aliases, load_groups, normalize_group_token


DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "publications" / "years"
SUBMITTED_FILE = DATA_DIR.parent / "submitted.yaml"


def load_year(path: Path) -> dict:
    if not path.exists():
        return {"items": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError(f"Invalid publication data: {path}")
    return data


def publications() -> list[tuple[Path, dict, dict]]:
    entries = []
    paths = sorted(DATA_DIR.glob("*.yaml"))
    if SUBMITTED_FILE.exists():
        paths.append(SUBMITTED_FILE)
    for path in paths:
        data = load_year(path)
        for item in data["items"]:
            if not isinstance(item, dict):
                raise ValueError(f"Invalid publication entry in {path}")
            entries.append((path, data, item))
    return entries


def find_publication(publication_id: str) -> tuple[Path, dict, dict]:
    matches = [entry for entry in publications() if entry[2].get("id") == publication_id]
    if len(matches) != 1:
        raise ValueError(f"Expected one publication with ID {publication_id!r}; found {len(matches)}.")
    return matches[0]


def is_unpublished(item: dict) -> bool:
    doi = str(item.get("doi") or "").lower()
    journal = str(item.get("journal") or "").lower()
    source = str(item.get("source") or "").lower()
    url = str(item.get("url") or "").lower()
    return (
        str(item.get("status") or "").lower() == "submitted"
        or doi.startswith(("10.26434/", "10.48550/arxiv."))
        or journal.startswith(("chemrxiv", "arxiv"))
        or source.startswith(("chemrxiv", "arxiv"))
        or url.startswith(("https://chemrxiv.org/", "http://chemrxiv.org/",
                           "https://arxiv.org/", "http://arxiv.org/"))
    )


def normalize_title(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", text))


def choose_publication() -> tuple[Path, dict, dict] | None:
    entries = [entry for entry in publications() if is_unpublished(entry[2])]
    while True:
        query = input("Title or part of title (0 to cancel): ").strip()
        if query == "0":
            return None
        query = normalize_title(query)
        if not query:
            print("Enter a title or part of a title.", file=sys.stderr)
            continue
        matches = [entry for entry in entries if query in normalize_title(str(entry[2].get("title") or ""))]
        if not matches:
            print("No unpublished publications matched. Try another title.", file=sys.stderr)
            continue
        print("\nMatching unpublished publications:")
        for index, (path, _, item) in enumerate(matches, 1):
            authors = "; ".join(str(author) for author in item.get("authors", []))
            year = item.get("year") or item.get("date") or "year unknown"
            print(f"  {index}. {item.get('title', '')}\n     {authors} | {year} | {path.name}")
        while True:
            choice = input("Select a number (0 to search again): ").strip()
            if choice == "0":
                break
            if choice.isdigit() and 1 <= int(choice) <= len(matches):
                return matches[int(choice) - 1]
            print(f"Enter a number from 0 to {len(matches)}.", file=sys.stderr)


def valid_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and not any(c.isspace() for c in value)


def ask_url(label: str, *, required: bool = False, default: str = "") -> str:
    while True:
        value = input(f"{label}{f' [{default}]' if default else ''}: ").strip() or default
        if (not value and not required) or valid_url(value):
            return value
        print("Enter a valid http(s) URL" + ("." if required else " or leave blank."), file=sys.stderr)


def ask_required(label: str) -> str:
    while True:
        value = input(f"{label}: ").strip()
        if value:
            return value
        print(f"{label} is required.", file=sys.stderr)


def ask_year(default: object = "") -> int:
    while True:
        raw = input(f"Publication year [{default}]: ").strip() or str(default)
        if raw.isdigit() and 1000 <= int(raw) <= 9999:
            return int(raw)
        print("Enter a four-digit year.", file=sys.stderr)


def published_metadata(doi: str, item: dict) -> dict | None:
    print(f"Looking up published DOI {doi} in Crossref...")
    try:
        record = fetch_crossref_record(doi)
    except (OSError, RuntimeError, yaml.YAMLError) as exc:
        raise RuntimeError(f"Crossref lookup failed for {doi}: {exc}. No changes were saved.") from exc
    if not isinstance(record, dict):
        raise ValueError("Crossref returned an invalid publication record.")
    returned_doi = normalize_doi(str(record.get("DOI") or ""))
    if returned_doi and returned_doi.casefold() != doi.casefold():
        raise ValueError(f"Crossref returned a different DOI: {returned_doi}")
    title = extract_title(record)
    authors = extract_authors(record)
    print(f"Crossref title: {title}")
    if authors:
        print(f"Crossref authors: {'; '.join(authors)}")
    if normalize_title(title) != normalize_title(str(item.get("title") or "")):
        print(f"Selected title: {item.get('title', '')}")
        if input("Do these titles refer to the same work? [y/N]: ").strip().lower() not in {"y", "yes"}:
            return None
    journal = extract_journal(record)
    year_record = {key: record[key] for key in ("published-print", "published-online", "issued") if key in record}
    try:
        year = extract_year(year_record)
    except RuntimeError:
        year = None
    return {
        "journal": journal or ask_required("Published journal (missing from Crossref)"),
        "year": year if year is not None and 1000 <= year <= 9999 else ask_year(),
        "volume": extract_volume(record) or input("Volume (missing from Crossref; optional): ").strip(),
        "issue": extract_issue(record) or input("Issue (missing from Crossref; optional): ").strip(),
        "pages": extract_pages(record) or input("Pages or article number (missing from Crossref; optional): ").strip(),
    }


def atomic_write(path: Path, text: str) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary_path = Path(handle.name)
            handle.write(text)
        os.chmod(temporary_path, path.stat().st_mode if path.exists() else 0o644)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def dump(data: dict) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)


def save_publication(source: Path, data: dict, item: dict, year: int) -> Path:
    target = DATA_DIR / f"{year}.yaml"
    if target == source:
        atomic_write(source, dump(data))
        return target

    target_data = load_year(target)
    if any(other.get("id") == item.get("id") for other in target_data["items"]):
        raise ValueError(f"Publication ID {item.get('id')!r} already exists in {target}.")
    original_target = target.read_text(encoding="utf-8") if target.exists() else None
    target_data["items"].append(item)
    data["items"].remove(item)
    atomic_write(target, dump(target_data))
    try:
        atomic_write(source, dump(data))
    except OSError:
        try:
            if original_target is None:
                target.unlink()
            else:
                atomic_write(target, original_target)
        except OSError as rollback_error:
            raise RuntimeError(f"Could not restore {target} after the source write failed: {rollback_error}") from rollback_error
        raise
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", nargs="?", help="Existing publication ID; omit to search by title.")
    args = parser.parse_args(argv)
    try:
        selected = find_publication(args.id) if args.id else choose_publication()
        if selected is None:
            print("Cancelled; no changes written.")
            return 0
        path, data, item = selected
        print(f"Updating: {item.get('title', '')}\nCurrent file: {path}")
        old_doi = str(item.get("doi") or "")
        repository = str(item.get("repository_url") or item.get("url") or "")
        if not repository and old_doi:
            repository = f"https://doi.org/{old_doi}"
        repository = ask_url("Repository URL (optional)", default=repository)
        while True:
            doi = normalize_doi(input("Published DOI (leave blank if there is none): "))
            if not doi or looks_like_doi(doi):
                break
            print("Enter a valid DOI or leave blank.", file=sys.stderr)
        if doi:
            if is_unpublished({"doi": doi}):
                raise ValueError("Enter the published article DOI, not a preprint DOI.")
            for other_path in sorted(DATA_DIR.glob("*.yaml")):
                for other in load_year(other_path)["items"]:
                    if (other_path != path or other.get("id") != item.get("id")) and normalize_doi(str(other.get("doi") or "")).casefold() == doi.casefold():
                        raise ValueError(f"Published DOI already exists in {other_path}: {other.get('id')}")

            metadata = published_metadata(doi, item)
            if metadata is None:
                print("Cancelled; no changes written.")
                return 0
            journal, year = metadata["journal"], metadata["year"]
            volume, issue, pages = metadata["volume"], metadata["issue"], metadata["pages"]
            url = ""
        else:
            journal = ask_required("Published journal")
            year = ask_year(item.get("year") or "")
            volume = input("Volume (optional): ").strip()
            issue = input("Issue (optional): ").strip()
            pages = input("Pages or article number (optional): ").strip()
            url = ask_url("Published article URL (required without DOI)", required=True)
        open_access = None
        if doi:
            try:
                open_access = fetch_openalex_open_access(doi)
            except (OSError, RuntimeError, json.JSONDecodeError) as exc:
                print(f"Could not check open-access status in OpenAlex: {exc}", file=sys.stderr)
            if open_access is None:
                print("OpenAlex did not provide an open-access status; enter it manually.")
            else:
                print(f"OpenAlex reports open access: {'yes' if open_access else 'no'}")
        if open_access is None:
            while True:
                response = input("Published article open access? [y/n; blank keeps current status]: ").strip().lower()
                if response in {"", "y", "yes", "n", "no"}:
                    if response:
                        open_access = response in {"y", "yes"}
                    break
                print("Enter y, n, or leave blank.", file=sys.stderr)

        updated = dict(item)
        for key in ("doi", "url", "repository_url", "volume", "issue", "pages", "journal_id", "status", "source"):
            updated.pop(key, None)
        updated.update(type="article", year=year, journal=journal)
        if path == SUBMITTED_FILE:
            aliases = group_aliases(load_groups())
            groups = list(updated.get("groups") or [])
            for tag in updated.get("tags") or []:
                group = aliases.get(normalize_group_token(str(tag)))
                if group and group.key not in groups:
                    groups.append(group.key)
            updated["groups"] = groups
        for key, value in (("doi", doi), ("url", url), ("repository_url", repository),
                           ("volume", volume), ("issue", issue), ("pages", pages)):
            if value:
                updated[key] = value
        if open_access is not None:
            updated["open_access"] = open_access
        print("\nProposed publication:\n" + dump(updated))
        if input("Save this update? [y/N]: ").strip().lower() not in {"y", "yes"}:
            print("Cancelled; no changes written.")
            return 0
        item.clear()
        item.update(updated)
        target = save_publication(path, data, item, year)
        print(f"Updated {target}. Build and deploy the site to publish the change.")
        return 0
    except (OSError, ValueError, RuntimeError, yaml.YAMLError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
