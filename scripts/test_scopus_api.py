#!/usr/bin/env python3

from __future__ import annotations

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


SCOPUS_SEARCH_URL = "https://api.elsevier.com/content/search/scopus"
DEFAULT_DOI = "10.1007/s00214-021-02775-4"


def normalize_doi(value: str) -> str:
    return value.strip().removeprefix("https://doi.org/").lower()


def fetch_citation_count(doi: str, api_key: str) -> int:
    query = urllib.parse.urlencode(
        {
            "query": f"DOI({doi})",
            "count": "1",
            "field": "prism:doi,citedby-count",
        }
    )
    request = urllib.request.Request(
        f"{SCOPUS_SEARCH_URL}?{query}",
        headers={
            "Accept": "application/json",
            "X-ELS-APIKey": api_key,
            "User-Agent": "kt-hugoblox-prototype/1.0 (Scopus API access check)",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload: Any = json.load(response)
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", "replace").replace(api_key, "[REDACTED]")
        message = f"Scopus API returned HTTP {error.code}."
        if details:
            message += f" Response: {details[:1000]}"
        if error.code in (401, 403):
            message += " Check the API key, Scopus API entitlement, and institutional network/VPN."
        elif error.code == 429:
            message += " This usually indicates a quota or request-rate limit."
        raise RuntimeError(message) from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Could not reach the Scopus API: {error}") from error
    except json.JSONDecodeError as error:
        raise RuntimeError("Scopus returned an invalid JSON response.") from error

    if not isinstance(payload, dict):
        raise RuntimeError("Scopus returned an unexpected response.")
    search_results = payload.get("search-results")
    if not isinstance(search_results, dict):
        raise RuntimeError("The response did not contain Scopus search results.")

    entries = search_results.get("entry", [])
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        raise RuntimeError("Scopus returned an unexpected entry list.")

    normalized_doi = normalize_doi(doi)
    matching_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and normalize_doi(str(entry.get("prism:doi", ""))) == normalized_doi
    ]
    if not matching_entries:
        raise RuntimeError(
            "The API responded, but did not return the test DOI. "
            "Check the DOI and whether this network has access to Scopus records."
        )

    citation_count = matching_entries[0].get("citedby-count")
    try:
        count = int(citation_count)
    except (TypeError, ValueError) as error:
        raise RuntimeError("Scopus did not return a valid cited-by count.") from error
    if count < 0:
        raise RuntimeError("Scopus returned a negative cited-by count.")
    return count


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Make a read-only Scopus Search API check for one DOI. "
            "The API key is requested interactively and is never saved."
        )
    )
    parser.add_argument(
        "--doi",
        default=DEFAULT_DOI,
        help=f"DOI to test (default: {DEFAULT_DOI})",
    )
    args = parser.parse_args()

    if not sys.stdin.isatty():
        print("Run this command from an interactive terminal.", file=sys.stderr)
        return 2

    try:
        api_key = getpass.getpass("Elsevier API key (input hidden): ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nAPI check cancelled.", file=sys.stderr)
        return 2
    if not api_key:
        print("An API key is required.", file=sys.stderr)
        return 2

    try:
        count = fetch_citation_count(args.doi, api_key)
    except RuntimeError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print("Scopus Search API access confirmed from this network.")
    print(f"DOI: {normalize_doi(args.doi)}")
    print(f"Scopus cited-by count: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
