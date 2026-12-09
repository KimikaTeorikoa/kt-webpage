#!/usr/bin/env python3
"""Store a Web of Science API key in a private local file."""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path


KEY_PATH = Path.home() / "LANA" / "Web" / "wos-api.key"


def main() -> int:
    key = getpass.getpass("Web of Science API key (input hidden): ").strip()
    if not key:
        print("Error: the key is empty.", file=sys.stderr)
        return 1
    try:
        KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(key + "\n")
    except FileExistsError:
        print(f"Error: {KEY_PATH} already exists; it was not overwritten.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Error storing the key: {error}", file=sys.stderr)
        return 1
    print(f"Key stored privately in {KEY_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
