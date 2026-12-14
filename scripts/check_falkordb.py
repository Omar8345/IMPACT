#!/usr/bin/env python3
"""Find the FALKORDB_SSL value that works, then optionally time a real analysis.

Reads FALKORDB_HOST/PORT/USERNAME/PASSWORD from the environment (source .env
first). Tries SSL off, then on, and prints which one answered RETURN 1.
Credentials are never printed.

    python scripts/check_falkordb.py
    python scripts/check_falkordb.py --time https://github.com/httpie/cli/pull/1327
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import graph  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--time", metavar="PR_URL", help="time a full hosted analysis")
    args = parser.parse_args()
    results = {}
    for value in ("false", "true"):
        os.environ["FALKORDB_SSL"] = value
        started = time.monotonic()
        try:
            graph.ping()
            results[value] = True
            print(f"FALKORDB_SSL={value}: OK ({time.monotonic() - started:.2f}s)")
        except Exception as exc:
            results[value] = False
            print(f"FALKORDB_SSL={value}: failed ({type(exc).__name__})")
    if results["true"]:
        working = "true"  # prefer TLS: the password must not cross the internet in plain text
    elif results["false"]:
        working = "false"
        print("Warning: only plain-text connections work; the password is sent unencrypted.")
    else:
        sys.exit("No SSL setting worked. Check host, port, username and password.")
    print(f"Use FALKORDB_SSL={working}")
    os.environ["FALKORDB_SSL"] = working
    if args.time:
        import hosted_app
        result = hosted_app.analyze(args.time)
        print(json.dumps(result["stats"], indent=2))


if __name__ == "__main__":
    main()
