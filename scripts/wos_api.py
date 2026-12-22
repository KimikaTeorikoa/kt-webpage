#!/usr/bin/env python3
"""Web of Science Starter API citation lookup."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from enrich_publication_links import normalize_doi


STARTER_URL = "https://api.clarivate.com/apis/wos-starter/v1/documents"


class WosFatalError(RuntimeError):
    """An error that makes further requests in this run unsafe or futile."""


def fetch_wos_json(url: str, api_key: str) -> Any:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "X-ApiKey": api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload: Any = json.load(response)
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", "replace").replace(api_key, "[REDACTED]")
        message = f"Web of Science Starter API returned HTTP {error.code}."
        if details:
            message += f" Response: {details[:1000]}"
        if error.code in (401, 403, 429) or 500 <= error.code < 600:
            raise WosFatalError(message + " Check access or quota before retrying.") from error
        raise RuntimeError(message) from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise WosFatalError(f"Could not reach the Web of Science API: {error}") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise WosFatalError("Web of Science returned invalid JSON.") from error
    return payload


def fetch_wos_citations(doi: str, api_key: str, uid: str | None = None) -> tuple[int, str]:
    doi = normalize_doi(doi)
    if not doi or '"' in doi or "\\" in doi:
        raise RuntimeError("Cannot safely search for this DOI in Web of Science.")
    if uid is not None:
        if not re.fullmatch(r"WOS:[A-Za-z0-9]+", uid):
            raise RuntimeError("The configured Web of Science identifier is invalid.")
        record = fetch_wos_json(f"{STARTER_URL}/{urllib.parse.quote(uid, safe='')}", api_key)
        if not isinstance(record, dict) or record.get("uid") != uid:
            raise RuntimeError("Web of Science returned a different record identifier.")
        return citation_from_record(record)
    query = urllib.parse.urlencode({"db": "WOS", "q": f'DO="{doi}"', "limit": 50})
    payload = fetch_wos_json(f"{STARTER_URL}?{query}", api_key)
    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        raise WosFatalError("Web of Science returned an unexpected response.")
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict) or type(metadata.get("total")) is not int:
        raise WosFatalError("Web of Science did not return a valid result count.")
    if metadata["total"] > 50:
        raise RuntimeError("Web of Science returned too many matches to verify this DOI.")
    matches = [
        hit for hit in payload["hits"]
        if isinstance(hit, dict)
        and isinstance(hit.get("identifiers"), dict)
        and normalize_doi(str(hit["identifiers"].get("doi", ""))) == doi
    ]
    if len(matches) != 1:
        raise RuntimeError(f"Web of Science returned {len(matches)} exact DOI matches; expected one.")
    return citation_from_record(matches[0])


def citation_from_record(record: dict[str, Any]) -> tuple[int, str]:
    citations = record.get("citations")
    if not isinstance(citations, list):
        raise WosFatalError(
            "Web of Science did not return citations; check that the plan includes times cited."
        )
    counts = [
        item.get("count") for item in citations
        if isinstance(item, dict) and item.get("db") == "WOS"
    ]
    if len(counts) != 1 or type(counts[0]) is not int or counts[0] < 0:
        raise WosFatalError("Web of Science did not return a valid Core Collection citation count.")
    uid = record.get("uid")
    if not isinstance(uid, str) or not re.fullmatch(r"WOS:[A-Za-z0-9]+", uid):
        raise RuntimeError("Web of Science returned an invalid record identifier.")
    return counts[0], f"https://www.webofscience.com/wos/woscc/full-record/{uid}"
