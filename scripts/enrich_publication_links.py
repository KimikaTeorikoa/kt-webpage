#!/usr/bin/env python3

from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
YEARS_DIR = ROOT / "data" / "publications" / "years"
LINKS_FILE = ROOT / "data" / "publications" / "citation_links.yaml"
METRICS_FILE = ROOT / "data" / "publications" / "citation_metrics.yaml"
USER_AGENT = "kt-hugoblox-prototype/1.0 (publication-link enrichment)"
OPENALEX_URL_PATTERN = re.compile(r"https://openalex\.org/W\d+$")
SCOPUS_URL_PATTERN = re.compile(r"https://www\.scopus\.com/pages/publications/\d+$")
OPENALEX_DOI_ALIASES = {
    "10.1002/(sici)1097-461x(1997)62:3<273::aid-qua5>3.3.co;2-y":
        "10.1002/(sici)1097-461x(1997)62:3<273::aid-qua5>3.0.co;2-t",
    "10.1101/2022.04.18.487732":
        "10.1038/s41467-023-44621-0",
}


def normalize_doi(value: str) -> str:
    doi = html.unescape(value.strip())
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.IGNORECASE)
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    return doi.strip().lower()


def normalize_name(value: str) -> list[str]:
    if "," in value:
        surname, given_names = value.split(",", 1)
        value = f"{given_names} {surname}"
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", value.lower())


def name_token_matches(wanted: str, actual: str) -> bool:
    return wanted == actual or (
        len(wanted) == 1 and actual.startswith(wanted)
    ) or (
        len(actual) == 1 and wanted.startswith(actual)
    )


def author_matches(authors: list[str], query: str) -> bool:
    wanted = normalize_name(query)
    if not wanted:
        return False
    for author in authors:
        actual = normalize_name(str(author))
        if not actual or actual[-1] != wanted[-1]:
            continue
        unmatched_tokens = actual[:-1].copy()
        for token in wanted[:-1]:
            match = next(
                (
                    index
                    for index, candidate in enumerate(unmatched_tokens)
                    if name_token_matches(token, candidate)
                ),
                None,
            )
            if match is None:
                break
            unmatched_tokens.pop(match)
        else:
            return True
    return False


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("The OpenAlex API returned an unexpected response.")
    return payload


def resolve_openalex_records(dois: list[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    resolved: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for offset in range(0, len(dois), 40):
        batch = dois[offset : offset + 40]
        query = urllib.parse.urlencode(
            {
                "filter": f"doi:{'|'.join(batch)}",
                "per-page": str(len(batch)),
                "select": "doi,id,cited_by_count",
            }
        )
        try:
            payload = fetch_json(f"https://api.openalex.org/works?{query}")
            results = payload.get("results")
            if not isinstance(results, list):
                raise ValueError("The OpenAlex API response does not contain a results list.")
        except (
            json.JSONDecodeError,
            urllib.error.HTTPError,
            urllib.error.URLError,
            TimeoutError,
            ValueError,
        ) as error:
            errors.extend(f"{doi}: {error}" for doi in batch)
            continue

        for record in results:
            if not isinstance(record, dict):
                continue
            doi = normalize_doi(str(record.get("doi", "")))
            if doi not in batch:
                continue
            openalex_url = str(record.get("id", ""))
            cited_by_count = record.get("cited_by_count")
            if not OPENALEX_URL_PATTERN.fullmatch(openalex_url):
                errors.append(f"{doi}: OpenAlex returned an invalid work URL.")
                continue
            if not isinstance(cited_by_count, int) or cited_by_count < 0:
                errors.append(f"{doi}: OpenAlex returned an invalid cited-by count.")
                continue
            resolved[doi] = {"url": openalex_url, "citations": cited_by_count}

    for doi in dois:
        if doi in resolved or any(error.startswith(f"{doi}:") for error in errors):
            continue
        doi_url = urllib.parse.quote(f"https://doi.org/{doi}", safe="")
        try:
            record = fetch_json(f"https://api.openalex.org/works/{doi_url}")
        except (
            json.JSONDecodeError,
            urllib.error.HTTPError,
            urllib.error.URLError,
            TimeoutError,
            ValueError,
        ) as error:
            errors.append(f"{doi}: no OpenAlex record found ({error}).")
            continue

        record_doi = normalize_doi(str(record.get("doi", "")))
        versioned_doi = re.fullmatch(rf"{re.escape(doi)}\.\d+", record_doi)
        known_alias = OPENALEX_DOI_ALIASES.get(doi) == record_doi
        if record_doi != doi and not versioned_doi and not known_alias:
            errors.append(f"{doi}: OpenAlex returned a different DOI.")
            continue
        openalex_url = str(record.get("id", ""))
        cited_by_count = record.get("cited_by_count")
        if not OPENALEX_URL_PATTERN.fullmatch(openalex_url):
            errors.append(f"{doi}: OpenAlex returned an invalid work URL.")
            continue
        if not isinstance(cited_by_count, int) or cited_by_count < 0:
            errors.append(f"{doi}: OpenAlex returned an invalid cited-by count.")
            continue
        resolved[doi] = {"url": openalex_url, "citations": cited_by_count}
    return resolved, errors


def normalize_scopus_url(value: str) -> str:
    value = value.strip()
    if value.isdecimal():
        return f"https://www.scopus.com/pages/publications/{value}"
    eid_match = re.fullmatch(r"2-s2\.0-(\d+)", value)
    if eid_match:
        return f"https://www.scopus.com/pages/publications/{eid_match.group(1)}"

    parsed = urllib.parse.urlsplit(value)
    path_match = re.fullmatch(r"/pages/publications/(\d+)", parsed.path)
    if (
        parsed.scheme == "https"
        and parsed.hostname == "www.scopus.com"
        and parsed.port in (None, 443)
        and path_match
    ):
        return f"https://www.scopus.com/pages/publications/{path_match.group(1)}"
    raise ValueError(f"Invalid Scopus identifier or URL: {value}")


def load_publications() -> list[dict[str, Any]]:
    publications: list[dict[str, Any]] = []
    for path in sorted(YEARS_DIR.glob("*.yaml")):
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for item in payload.get("items", []):
            if not isinstance(item, dict):
                continue
            item["_source_file"] = path.name
            publications.append(item)
    return publications


def load_links() -> dict[str, dict[str, str]]:
    payload = yaml.safe_load(LINKS_FILE.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"{LINKS_FILE} must contain a YAML mapping.")
    links = payload.get("links", {})
    if not isinstance(links, dict):
        raise ValueError(f"The 'links' value in {LINKS_FILE} must be a mapping.")

    normalized: dict[str, dict[str, str]] = {}
    for doi, values in links.items():
        if not isinstance(values, dict):
            raise ValueError(f"Link data for DOI {doi!r} must be a mapping.")
        doi_key = normalize_doi(str(doi))
        normalized_values: dict[str, str] = {}
        for source in ("openalex", "scopus"):
            value = values.get(source)
            if value:
                url = str(value).strip()
                pattern = OPENALEX_URL_PATTERN if source == "openalex" else SCOPUS_URL_PATTERN
                if not pattern.fullmatch(url):
                    raise ValueError(f"Invalid {source} URL for DOI {doi_key}: {url}")
                normalized_values[source] = url
        normalized[doi_key] = normalized_values
    return normalized


def load_scopus_map(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a YAML mapping.")
    source_links = payload.get("links", payload)
    if not isinstance(source_links, dict):
        raise ValueError(f"The Scopus link map in {path} must be a mapping.")

    scopus_links: dict[str, dict[str, Any]] = {}
    for doi, value in source_links.items():
        if not isinstance(value, dict):
            value = {"scopus": value}
        record: dict[str, Any] = {}
        scopus_url = value.get("scopus")
        if scopus_url:
            record["url"] = normalize_scopus_url(str(scopus_url))
        citations = value.get("scopus_citations", value.get("citations"))
        if citations is not None:
            try:
                citations = int(citations)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Invalid Scopus citation count for DOI {doi}: {citations}") from error
            if citations < 0:
                raise ValueError(f"Invalid Scopus citation count for DOI {doi}: {citations}")
            record["citations"] = citations
        if record:
            scopus_links[normalize_doi(str(doi))] = record
    return scopus_links


def load_citation_metrics() -> dict[str, dict[str, Any]]:
    if not METRICS_FILE.exists():
        return {}
    payload = yaml.safe_load(METRICS_FILE.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"{METRICS_FILE} must contain a YAML mapping.")
    metrics = payload.get("metrics", {})
    if not isinstance(metrics, dict):
        raise ValueError(f"The 'metrics' value in {METRICS_FILE} must be a mapping.")
    normalized: dict[str, dict[str, Any]] = {}
    for doi, values in metrics.items():
        if not isinstance(values, dict):
            raise ValueError(f"Citation metrics for DOI {doi!r} must be a mapping.")
        normalized[normalize_doi(str(doi))] = values
    return normalized


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resolve citation links and counts by publication author or year."
    )
    parser.add_argument("--author", help='Match an author name, e.g. "Jose M. Mercero".')
    parser.add_argument("--year", type=int, help="Limit to one publication year.")
    parser.add_argument(
        "--scopus-map",
        type=Path,
        help="Import DOI-to-Scopus IDs/URLs from a YAML mapping.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write citation links and counts to the publication data sidecars.",
    )
    args = parser.parse_args()
    if not args.author and args.year is None:
        parser.error("provide at least one selector: --author and/or --year")
    return args


def main() -> int:
    args = parse_args()
    links = load_links()
    scopus_map = load_scopus_map(args.scopus_map)
    citation_metrics = load_citation_metrics()
    publications = load_publications()
    inline_metric_dois = {
        normalize_doi(str(item["doi"]))
        for item in publications
        if item.get("doi") and isinstance(item.get("citation_metrics"), dict)
        and item.get("citation_metrics")
    }
    selected: list[dict[str, Any]] = []
    for item in publications:
        if args.year is not None and int(item.get("year", 0) or 0) != args.year:
            continue
        if args.author and not author_matches(item.get("authors") or [], args.author):
            continue
        if item.get("doi"):
            selected.append(item)

    if not selected:
        print("No DOI-bearing publications matched the requested selectors.")
        return 1

    errors: list[str] = []
    missing_scopus: list[str] = []
    unique_dois = sorted({normalize_doi(str(item["doi"])) for item in selected})
    openalex_records, openalex_errors = resolve_openalex_records(unique_dois)
    errors.extend(openalex_errors)
    for error in openalex_errors:
        print(f"ERROR: {error}")
    openalex_updates = 0
    scopus_updates = 0
    citation_updates = 0
    as_of = date.today().isoformat()
    print(f"Selected {len(selected)} publications with DOIs ({len(unique_dois)} unique).")
    for doi in unique_dois:
        item_links = links.setdefault(doi, {})
        supplied_scopus = scopus_map.get(doi)
        if supplied_scopus:
            supplied_url = supplied_scopus.get("url")
            existing_scopus = item_links.get("scopus")
            if supplied_url and existing_scopus and existing_scopus != supplied_url:
                message = f"{doi}: Scopus map conflicts with the existing URL."
                errors.append(message)
                print(f"ERROR: {message}")
            elif supplied_url and not existing_scopus:
                item_links["scopus"] = supplied_url
                scopus_updates += 1
                print(f"Imported Scopus: {doi} -> {supplied_url}")
            scopus_count = supplied_scopus.get("citations")
            if scopus_count is not None and doi not in inline_metric_dois:
                existing_metrics = citation_metrics.setdefault(doi, {})
                if (
                    existing_metrics.get("scopus") != scopus_count
                    or existing_metrics.get("as_of") != as_of
                ):
                    existing_metrics["scopus"] = scopus_count
                    existing_metrics["as_of"] = as_of
                    citation_updates += 1

        openalex_record = openalex_records.get(doi)
        if openalex_record:
            openalex_url = openalex_record["url"]
            if item_links.get("openalex") != openalex_url:
                item_links["openalex"] = openalex_url
                openalex_updates += 1
                print(f"Resolved OpenAlex: {doi} -> {openalex_url}")
            if doi not in inline_metric_dois:
                existing_metrics = citation_metrics.setdefault(doi, {})
                if (
                    existing_metrics.get("openalex") != openalex_record["citations"]
                    or existing_metrics.get("as_of") != as_of
                ):
                    existing_metrics["openalex"] = openalex_record["citations"]
                    existing_metrics["as_of"] = as_of
                    citation_updates += 1
        if "scopus" not in item_links:
            missing_scopus.append(doi)

    updates = openalex_updates + scopus_updates + citation_updates
    if args.write and updates:
        if openalex_updates or scopus_updates:
            serialized_links = yaml.safe_dump(
                {"links": links},
                sort_keys=False,
                allow_unicode=True,
                width=1000,
            )
            LINKS_FILE.write_text(serialized_links, encoding="utf-8")
        if citation_updates:
            serialized_metrics = yaml.safe_dump(
                {"metrics": citation_metrics},
                sort_keys=False,
                allow_unicode=True,
                width=1000,
            )
            METRICS_FILE.write_text(serialized_metrics, encoding="utf-8")
        print(f"Wrote {openalex_updates} OpenAlex and {scopus_updates} Scopus URLs.")
        print(f"Wrote {citation_updates} citation metric updates.")
    elif updates:
        print(
            f"Dry run: {openalex_updates} OpenAlex URLs, {scopus_updates} Scopus URLs, "
            f"and {citation_updates} citation metric updates; pass --write to save."
        )
    else:
        print("No citation links or metrics needed to be updated.")

    if missing_scopus:
        print("Scopus links still needed (add them to citation_links.yaml):")
        for doi in missing_scopus:
            print(f"  {doi}")
    if errors:
        print(f"Encountered {len(errors)} unresolved or conflicting record(s).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
