#!/usr/bin/env python3

from __future__ import annotations

import argparse
import calendar
import logging
import os
import stat
import subprocess
import sys
from datetime import date, timedelta
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

import yaml

from enrich_publication_links import (
    METRICS_FILE,
    load_citation_metrics,
    load_links,
    load_publications,
    normalize_doi,
    resolve_openalex_records,
)
from scopus_api import fetch_citation_count


KEYCHAIN_SERVICE = "kt-hugoblox-prototype-scopus-api"
KEYCHAIN_COMMAND = "/usr/bin/security"
DEFAULT_LOG_FILE = Path.home() / "pobmelat" / "citation-update.log"
SOURCES = ("openalex", "scopus")
LOGGER = logging.getLogger("citation_updater")


def configure_logging(log_file: Path, quiet: bool) -> None:
    log_file = log_file.expanduser()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        backupCount=30,
        encoding="utf-8",
    )
    handlers: list[logging.Handler] = [file_handler]
    if not quiet:
        handlers.append(logging.StreamHandler(sys.stdout))
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for handler in LOGGER.handlers[:]:
        LOGGER.removeHandler(handler)
        handler.close()
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for handler in handlers:
        handler.setFormatter(formatter)
        LOGGER.addHandler(handler)


def interval_days(year: int, today: date) -> int | None:
    age = today.year - year
    if age < 10:
        return 15
    if age < 20:
        return 21
    return None


def next_month(value: date) -> date:
    year = value.year + (value.month == 12)
    month = 1 if value.month == 12 else value.month + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def parse_checked_date(value: Any, doi: str, source: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{doi}: {source} check date must be an ISO date.")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{doi}: invalid {source} check date {value!r}.") from error


def last_checked(record: dict[str, Any], doi: str, source: str) -> date | None:
    source_date = record.get(f"{source}_as_of")
    if source_date is not None:
        return parse_checked_date(source_date, doi, source)
    if record.get(source) is not None and record.get("as_of") is not None:
        return parse_checked_date(record["as_of"], doi, source)
    return None


def is_due(
    record: dict[str, Any],
    doi: str,
    source: str,
    year: int,
    today: date,
    force: bool,
) -> bool:
    if force or record.get(source) is None:
        return True
    checked = last_checked(record, doi, source)
    if checked is None:
        return True
    days = interval_days(year, today)
    next_check = checked + timedelta(days=days) if days is not None else next_month(checked)
    return today >= next_check


def defer_monthly_during_recent_run(
    due_by_source: dict[str, list[str]],
    years: dict[str, int],
    today: date,
    force: bool,
) -> int:
    if force:
        return 0
    has_recent_due = any(
        today.year - years[doi] < 10
        for source_dois in due_by_source.values()
        for doi in source_dois
    )
    if not has_recent_due:
        return 0

    monthly_dois = {
        doi
        for source_dois in due_by_source.values()
        for doi in source_dois
        if today.year - years[doi] >= 20
    }
    if not monthly_dois:
        return 0
    for source, source_dois in due_by_source.items():
        due_by_source[source] = [doi for doi in source_dois if doi not in monthly_dois]
    return len(monthly_dois)


def get_keychain_api_key() -> str:
    try:
        result = subprocess.run(
            [KEYCHAIN_COMMAND, "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError as error:
        raise RuntimeError("The macOS `security` command is unavailable.") from error
    except subprocess.CalledProcessError as error:
        details = (error.stderr or "").strip()
        message = f"Could not read macOS Keychain service {KEYCHAIN_SERVICE!r}."
        if details:
            message += f" {details}"
        raise RuntimeError(message) from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Timed out while reading the API key from macOS Keychain.") from error

    api_key = result.stdout.strip()
    if not api_key:
        raise RuntimeError(f"The Keychain item {KEYCHAIN_SERVICE!r} contains an empty key.")
    return api_key


def get_file_api_key(path: Path) -> str:
    path = path.expanduser()
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f"Scopus key file is not a regular file: {path}")
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError(f"Scopus key file must be owned by this user and private: {path}")
        api_key = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f"Could not read Scopus key file {path}: {error}") from error
    if not api_key:
        raise RuntimeError(f"Scopus key file is empty: {path}")
    return api_key


def collect_publication_data(
    publications: list[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, dict[str, Any]], list[str]]:
    years_by_doi: dict[str, set[int]] = {}
    inline_metrics: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for item in publications:
        if not item.get("doi"):
            continue
        doi = normalize_doi(str(item["doi"]))
        try:
            year = int(item.get("year") or 0)
        except (TypeError, ValueError):
            year = 0
        if year <= 0:
            errors.append(f"{doi}: publication has no valid year.")
            continue
        years_by_doi.setdefault(doi, set()).add(year)

        values = item.get("citation_metrics")
        if isinstance(values, dict) and values:
            existing = inline_metrics.setdefault(doi, {})
            for key, value in values.items():
                if key not in existing:
                    existing[key] = value
                elif existing[key] != value:
                    errors.append(f"{doi}: conflicting inline citation metric {key!r}.")

    years: dict[str, int] = {}
    for doi, doi_years in years_by_doi.items():
        if len(doi_years) != 1:
            errors.append(f"{doi}: duplicate publication records have conflicting years.")
            continue
        years[doi] = next(iter(doi_years))
    return years, inline_metrics, errors


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Refresh due OpenAlex and Scopus citation counts. "
            "No sidecar is written unless --write is supplied."
        )
    )
    parser.add_argument(
        "--source",
        choices=("both", *SOURCES),
        default="both",
        help="Citation source(s) to refresh (default: both).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Limit the run to this many due DOIs (useful for a pilot update).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Refresh selected linked DOI regardless of their last-check date.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write successful results to citation_metrics.yaml.",
    )
    parser.add_argument(
        "--scopus-key-file",
        type=Path,
        help="Read the Scopus API key from a private file instead of the macOS Keychain.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=DEFAULT_LOG_FILE,
        help=f"Execution log path (default: {DEFAULT_LOG_FILE}).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Write logs to the log file only; useful for cron.",
    )
    return parser.parse_args()


def run_update(args: argparse.Namespace) -> int:
    if args.limit is not None and args.limit < 1:
        LOGGER.error("--limit must be a positive integer.")
        return 2

    today = date.today()
    publications = load_publications()
    links = load_links()
    metrics = load_citation_metrics()
    years, inline_metrics, errors = collect_publication_data(publications)
    for error in errors:
        LOGGER.error(error)

    selected_sources = SOURCES if args.source == "both" else (args.source,)
    due_by_source: dict[str, list[str]] = {source: [] for source in selected_sources}
    for doi, year in years.items():
        linked_sources = links.get(doi, {})
        combined_metrics = dict(inline_metrics.get(doi, {}))
        combined_metrics.update(metrics.get(doi, {}))
        for source in selected_sources:
            if source not in linked_sources:
                continue
            try:
                due = is_due(
                    combined_metrics,
                    doi,
                    source,
                    year,
                    today,
                    args.force,
                )
            except ValueError as error:
                errors.append(str(error))
                LOGGER.error("%s", error)
                due = True
            if due:
                due_by_source[source].append(doi)

    deferred_monthly_count = defer_monthly_during_recent_run(
        due_by_source,
        years,
        today,
        args.force,
    )
    if deferred_monthly_count:
        LOGGER.info(
            "Deferred %d monthly DOI because recent-article counts are due; "
            "they will be retried on the next weekday run.",
            deferred_monthly_count,
        )

    due_dois = sorted({doi for source_dois in due_by_source.values() for doi in source_dois})
    if args.limit is not None:
        limited_dois = set(due_dois[: args.limit])
        due_by_source = {
            source: [doi for doi in source_dois if doi in limited_dois]
            for source, source_dois in due_by_source.items()
        }
    LOGGER.info("Date: %s", today.isoformat())
    LOGGER.info(
        "Due DOI: %s",
        ", ".join(f"{source}={len(source_dois)}" for source, source_dois in due_by_source.items()),
    )
    if not any(due_by_source.values()):
        LOGGER.info("No linked citation counts are due.")
        return 1 if errors else 0

    updates: dict[str, dict[str, Any]] = {}
    as_of = today.isoformat()
    openalex_dois = due_by_source.get("openalex", [])
    if openalex_dois:
        records, lookup_errors = resolve_openalex_records(openalex_dois)
        errors.extend(lookup_errors)
        for error in lookup_errors:
            LOGGER.error("%s", error)
        for doi, record in records.items():
            updates.setdefault(doi, {})["openalex"] = record["citations"]

    scopus_dois = due_by_source.get("scopus", [])
    if scopus_dois:
        try:
            api_key = (
                get_file_api_key(args.scopus_key_file)
                if args.scopus_key_file is not None
                else get_keychain_api_key()
            )
        except RuntimeError as error:
            errors.append(str(error))
            LOGGER.error("%s", error)
        else:
            for doi in scopus_dois:
                try:
                    updates.setdefault(doi, {})["scopus"] = fetch_citation_count(doi, api_key)
                except RuntimeError as error:
                    message = f"{doi}: {error}"
                    errors.append(message)
                    LOGGER.error("%s", message)

    for doi, sources in updates.items():
        for source, count in sources.items():
            previous = metrics.get(doi, {}).get(source, inline_metrics.get(doi, {}).get(source))
            LOGGER.info("%s: %s %r -> %s", source, doi, previous, count)
            entry = metrics.setdefault(doi, {})
            entry[source] = count
            entry[f"{source}_as_of"] = as_of

    if args.write and updates:
        serialized = yaml.safe_dump(
            {"metrics": metrics},
            sort_keys=False,
            allow_unicode=True,
            width=1000,
        )
        METRICS_FILE.write_text(serialized, encoding="utf-8")
        LOGGER.info("Wrote %d citation counts.", sum(len(sources) for sources in updates.values()))
    elif updates:
        LOGGER.info("Dry run: no files changed; pass --write to save successful results.")

    if errors:
        LOGGER.error(
            "Encountered %d error(s); failed sources were not marked as refreshed.",
            len(errors),
        )
        return 1
    return 0


def main() -> int:
    args = parse_args()
    try:
        configure_logging(args.log_file, args.quiet)
    except OSError as error:
        print(f"ERROR: Could not configure the execution log: {error}", file=sys.stderr)
        return 1

    LOGGER.info(
        "Run started (source=%s, force=%s, limit=%s, write=%s).",
        args.source,
        args.force,
        args.limit,
        args.write,
    )
    status = 1
    try:
        status = run_update(args)
        return status
    finally:
        LOGGER.info("Run finished (exit status %d).", status)


if __name__ == "__main__":
    raise SystemExit(main())
