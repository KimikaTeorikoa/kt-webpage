#!/usr/bin/env python3

from __future__ import annotations

import argparse
import getpass
import sys
from scopus_api import fetch_citation_count, normalize_doi


DEFAULT_DOI = "10.1007/s00214-021-02775-4"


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
