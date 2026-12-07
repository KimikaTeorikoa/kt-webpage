#!/usr/bin/env python3

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


SCOPUS_SEARCH_URL = "https://api.elsevier.com/content/search/scopus"


def normalize_doi(value: str) -> str:
    doi = html.unescape(value.strip())
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.IGNORECASE)
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    return doi.strip().lower()


def fetch_citation_count(doi: str, api_key: str) -> int:
    normalized_doi = normalize_doi(doi)
    query = urllib.parse.urlencode(
        {
            "query": f"DOI({normalized_doi})",
            "count": "1",
            "field": "prism:doi,citedby-count",
        }
    )
    request = urllib.request.Request(
        f"{SCOPUS_SEARCH_URL}?{query}",
        headers={
            "Accept": "application/json",
            "X-ELS-APIKey": api_key,
            "User-Agent": "kt-hugoblox-prototype/1.0 (Scopus citation metrics)",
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

    matching_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and normalize_doi(str(entry.get("prism:doi", ""))) == normalized_doi
    ]
    if not matching_entries:
        raise RuntimeError(
            "The API responded, but did not return this DOI. "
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
