#!/usr/bin/env python3

from __future__ import annotations

import argparse
import calendar
import fcntl
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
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
    normalize_name,
    resolve_openalex_records,
)
from group_metadata import ROOT, load_front_matter
from scopus_api import fetch_citation_count
from wos_api import WosFatalError, fetch_wos_citations


KEYCHAIN_SERVICE = "kt-hugoblox-prototype-scopus-api"
KEYCHAIN_COMMAND = "/usr/bin/security"
DEFAULT_LOG_FILE = Path.home() / "LANA" / "Web" / "LOGs" / "citation-update.log"
LOCK_FILE = Path.home() / "LANA" / "Web" / "LOGs" / ".citation-update.lock"
SOURCES = ("openalex", "scopus")
WOS_KEYCHAIN_SERVICE = "kt-hugoblox-prototype-wos-api"
LOGGER = logging.getLogger("citation_updater")
MERCERO_PROFILE = ROOT / "content" / "people" / "jose-m-mercero.md"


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
    if age < 5:
        return 7
    if age < 15:
        return 14
    if age < 30:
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


def next_source_check(
    record: dict[str, Any], doi: str, source: str, year: int, today: date,
) -> date:
    if record.get(source) is None:
        return today
    checked = last_checked(record, doi, source)
    if checked is None:
        return today
    days = interval_days(year, today)
    due = checked + timedelta(days=days) if days is not None else next_month(checked)
    if due > today and due.year > today.year:
        days = interval_days(year, date(today.year + 1, 1, 1))
        due = checked + timedelta(days=days) if days is not None else next_month(checked)
    return max(today, due)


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
    return next_source_check(record, doi, source, year, today) <= today


def log_next_source_checks(
    years: dict[str, int],
    links: dict[str, Any],
    metrics: dict[str, dict[str, Any]],
    inline_metrics: dict[str, dict[str, Any]],
    excluded_dois: set[str],
    today: date,
) -> None:
    for source in SOURCES:
        next_dates: list[date] = []
        invalid = False
        for doi, year in years.items():
            if doi in excluded_dois or source not in links.get(doi, {}):
                continue
            combined = dict(inline_metrics.get(doi, {}))
            combined.update(metrics.get(doi, {}))
            try:
                next_dates.append(next_source_check(combined, doi, source, year, today))
            except ValueError as error:
                LOGGER.warning("Cannot calculate next %s check: %s", source, error)
                invalid = True
        if invalid:
            LOGGER.info("%s: next eligible check unavailable (invalid check date).", source)
        elif not next_dates:
            LOGGER.info("%s: next eligible check unavailable (no linked publications).", source)
        else:
            next_date = min(next_dates)
            days = (next_date - today).days
            label = "already due" if days == 0 else next_date.isoformat()
            LOGGER.info("%s: next eligible check in %d day(s) (%s).", source, days, label)


def get_keychain_api_key(service: str = KEYCHAIN_SERVICE) -> str:
    try:
        result = subprocess.run(
            [KEYCHAIN_COMMAND, "find-generic-password", "-s", service, "-w"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError as error:
        raise RuntimeError("The macOS `security` command is unavailable.") from error
    except subprocess.CalledProcessError as error:
        details = (error.stderr or "").strip()
        message = f"Could not read macOS Keychain service {service!r}."
        if details:
            message += f" {details}"
        raise RuntimeError(message) from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Timed out while reading the API key from macOS Keychain.") from error

    api_key = result.stdout.strip()
    if not api_key:
        raise RuntimeError(f"The Keychain item {service!r} contains an empty key.")
    return api_key


def get_file_api_key(path: Path, source: str = "Scopus") -> str:
    path = path.expanduser()
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f"{source} key file is not a regular file: {path}")
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError(f"{source} key file must be owned by this user and private: {path}")
        api_key = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f"Could not read {source} key file {path}: {error}") from error
    if not api_key:
        raise RuntimeError(f"{source} key file is empty: {path}")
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


def mercero_publication_titles(publications: list[dict[str, Any]]) -> dict[str, str]:
    profile = load_front_matter(MERCERO_PROFILE)
    aliases = profile.get("publication_names")
    if not isinstance(aliases, list) or not aliases:
        raise ValueError(f"{MERCERO_PROFILE}: publication_names must be a non-empty list.")
    normalized_aliases = {"".join(normalize_name(str(alias))) for alias in aliases}
    titles: dict[str, str] = {}
    for item in publications:
        if not item.get("doi"):
            continue
        authors = item.get("authors") or []
        if "jose-m-mercero" not in (item.get("profile_ids") or []) and not any(
            "".join(normalize_name(str(author))) in normalized_aliases for author in authors
        ):
            continue
        doi = normalize_doi(str(item["doi"]))
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            LOGGER.warning("%s: Jose M. Mercero publication has no title.", doi)
            title = "[title unavailable]"
        titles.setdefault(doi, " ".join(title.split()))
    return titles


def log_mercero_change(
    titles: dict[str, str], doi: str, source: str, previous: Any, count: int, write: bool,
) -> None:
    if doi in titles and previous != count:
        LOGGER.info(
            "Jose M. Mercero citation change%s: %s | %s | %s | %r -> %s",
            "" if write else " (dry run)", source, doi, titles[doi], previous, count,
        )


def is_wos_preprint(item: dict[str, Any]) -> bool:
    doi = normalize_doi(str(item.get("doi") or ""))
    source = str(item.get("journal") or "").casefold()
    return (
        any(name in source for name in ("arxiv", "biorxiv", "medrxiv", "chemrxiv"))
        or doi.startswith(("10.26434/", "10.48550/arxiv."))
        or bool(re.match(r"^10\.1101/(?:\d{4}\.\d{2}\.\d{2}\.\d+|\d{5,})(?:v\d+)?$", doi))
    )


def save_metrics(metrics: dict[str, dict[str, Any]]) -> None:
    serialized = yaml.safe_dump(
        {"metrics": metrics}, sort_keys=False, allow_unicode=True, width=1000
    )
    mode = stat.S_IMODE(METRICS_FILE.stat().st_mode) if METRICS_FILE.exists() else 0o644
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=METRICS_FILE.parent, delete=False
    ) as file:
        temporary = Path(file.name)
        try:
            file.write(serialized)
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.replace(temporary, METRICS_FILE)
        finally:
            temporary.unlink(missing_ok=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Refresh due OpenAlex, Scopus, or Web of Science citation counts. "
            "No sidecar is written unless --write is supplied."
        )
    )
    parser.add_argument(
        "--source",
        choices=("both", *SOURCES, "wos"),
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
        help="Refresh selected DOI regardless of their last-check date.",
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
        "--wos-key-file",
        type=Path,
        help="Read the Web of Science Starter API key from a private file instead of the macOS Keychain.",
    )
    parser.add_argument(
        "--wos-thursday-schedule",
        action="store_true",
        help="Legacy cron option; WoS now uses the same age-based schedule as other sources.",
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
    args = parser.parse_args()
    if args.wos_thursday_schedule and args.source != "wos":
        parser.error("--wos-thursday-schedule requires --source wos")
    return args


def run_update(args: argparse.Namespace) -> int:
    if args.limit is not None and args.limit < 1:
        LOGGER.error("--limit must be a positive integer.")
        return 2
    if args.wos_thursday_schedule:
        LOGGER.warning(
            "--wos-thursday-schedule is deprecated; WoS now uses the age-based schedule."
        )

    today = date.today()
    publications = load_publications()
    links = load_links()
    metrics = load_citation_metrics()
    saved_metrics = {doi: entry.copy() for doi, entry in metrics.items()} if not args.write else metrics
    years, inline_metrics, errors = collect_publication_data(publications)
    mercero_titles = mercero_publication_titles(publications)
    excluded_dois = {
        normalize_doi(str(item["doi"]))
        for item in publications
        if item.get("doi") and item.get("citation_updates_excluded") is True
    }
    wos_preprints = {
        normalize_doi(str(item["doi"]))
        for item in publications
        if item.get("doi") and is_wos_preprint(item)
    }
    wos_excluded = {
        normalize_doi(str(item["doi"]))
        for item in publications
        if item.get("doi") and item.get("wos_updates_excluded") is True
    }
    for error in errors:
        LOGGER.error(error)

    selected_sources = SOURCES if args.source == "both" else (args.source,)
    due_by_source: dict[str, list[str]] = {source: [] for source in selected_sources}
    for doi, year in years.items():
        if doi in excluded_dois:
            continue
        linked_sources = links.get(doi, {})
        combined_metrics = dict(inline_metrics.get(doi, {}))
        combined_metrics.update(metrics.get(doi, {}))
        for source in selected_sources:
            if source == "wos" and (doi in wos_preprints or doi in wos_excluded):
                continue
            if source != "wos" and source not in linked_sources:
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
        LOGGER.info("No citation counts are due.")
        if "wos" in selected_sources:
            LOGGER.info("WoS citation changes: 0 (no records checked).")
        log_next_source_checks(years, links, saved_metrics, inline_metrics, excluded_dois, today)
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

    wos_dois = due_by_source.get("wos", [])
    wos_urls: dict[str, str] = {}
    wos_previous: dict[str, Any] = {}
    if wos_dois:
        try:
            wos_key = (
                get_file_api_key(args.wos_key_file, "Web of Science")
                if args.wos_key_file is not None
                else get_keychain_api_key(WOS_KEYCHAIN_SERVICE)
            )
        except RuntimeError as error:
            errors.append(str(error))
            LOGGER.error("%s", error)
        else:
            for index, doi in enumerate(wos_dois):
                if index:
                    time.sleep(1.05)
                try:
                    wos_uid = metrics.get(doi, {}).get("wos_uid")
                    if wos_uid is not None and not isinstance(wos_uid, str):
                        raise RuntimeError("The configured Web of Science identifier must be a string.")
                    if wos_uid is None:
                        count, url = fetch_wos_citations(doi, wos_key)
                    else:
                        count, url = fetch_wos_citations(doi, wos_key, wos_uid)
                    updates.setdefault(doi, {})["wos"] = count
                    wos_urls[doi] = url
                    wos_previous[doi] = metrics.get(doi, {}).get(
                        "wos", inline_metrics.get(doi, {}).get("wos")
                    )
                    log_mercero_change(mercero_titles, doi, "wos", wos_previous[doi], count, args.write)
                    if args.write:
                        entry = metrics.setdefault(doi, {})
                        entry.update({"wos": count, "wos_as_of": as_of, "wos_url": url})
                        if len(wos_urls) % 25 == 0:
                            save_metrics(metrics)
                            LOGGER.info("Saved %d Web of Science results so far.", len(wos_urls))
                except WosFatalError as error:
                    errors.append(f"{doi}: {error}")
                    LOGGER.error("%s: %s Stopping WoS requests.", doi, error)
                    break
                except RuntimeError as error:
                    errors.append(f"{doi}: {error}")
                    LOGGER.error("%s: %s", doi, error)

    for doi, sources in updates.items():
        for source, count in sources.items():
            previous = (
                wos_previous[doi]
                if source == "wos"
                else metrics.get(doi, {}).get(source, inline_metrics.get(doi, {}).get(source))
            )
            LOGGER.info("%s: %s %r -> %s", source, doi, previous, count)
            if source != "wos":
                log_mercero_change(mercero_titles, doi, source, previous, count, args.write)
            entry = metrics.setdefault(doi, {})
            entry[source] = count
            entry[f"{source}_as_of"] = as_of
            if source == "wos":
                entry["wos_url"] = wos_urls[doi]

    if args.write and updates:
        save_metrics(metrics)
        LOGGER.info("Wrote %d citation counts.", sum(len(sources) for sources in updates.values()))
    elif updates:
        LOGGER.info("Dry run: no files changed; pass --write to save successful results.")

    if "wos" in selected_sources:
        changed_wos = [
            (doi, wos_previous[doi], sources["wos"])
            for doi, sources in updates.items()
            if "wos" in sources and wos_previous[doi] != sources["wos"]
        ]
        LOGGER.info("WoS citation changes: %d (%d successful results).", len(changed_wos), len(wos_urls))
        for doi, previous, count in changed_wos:
            LOGGER.info("  %s: %r -> %s", doi, previous, count)

    log_next_source_checks(years, links, saved_metrics, inline_metrics, excluded_dois, today)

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
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOCK_FILE.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                LOGGER.error("Another citation update is running; retry later.")
                return status
            status = run_update(args)
        return status
    except OSError as error:
        LOGGER.error("Citation update failed: %s", error)
        return status
    finally:
        LOGGER.info("Run finished (exit status %d).", status)


if __name__ == "__main__":
    raise SystemExit(main())
