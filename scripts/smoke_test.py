#!/usr/bin/env python3
"""Smoke-test a deployed IMPACT API with the HTTPie PR #1327 sample.

    python scripts/smoke_test.py https://your-preview.vercel.app \
        [--site https://your-preview.vercel.app] \
        [--save-dir web/saved]

Checks /health, the sample analysis against the published numbers, and input
validation.
With --save-dir, the live responses for the front page's samples are written
there as the "saved results" the page falls back to when the API is down.
Uses only the standard library. Exits non-zero on the first failed check.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path
import time
import urllib.error
import urllib.request

HTTPIE = "https://github.com/httpie/cli/pull/1327"
HEAD = "17ec3be6512919fafae4300083e03580d4a00ff2"
FOCUS = "httpie/sessions.py::Session.__init__"
FOCUS_TEST = "tests/test_sessions.py::test_secure_cookies_on_localhost"
REQUESTS = "https://github.com/psf/requests/pull/6644"
failures = 0


def save(path, result):
    result = dict(result, source="saved",
                  saved_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"     saved {path}")


def call(method, url, body=None, origin=None, timeout=150):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("User-Agent", "impact-smoke-test")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if origin:
        request.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))
    if not ok:
        failures += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("api")
    parser.add_argument("--site", help="front page URL to fetch and check")
    parser.add_argument("--save-dir", help="write live sample results here for the front page")
    args = parser.parse_args()
    api = args.api.rstrip("/")

    started = time.monotonic()
    status, _, body = call("GET", api + "/health")
    check("GET /health returns 200 ok", status == 200 and json.loads(body).get("status") == "ok",
          f"HTTP {status} in {time.monotonic() - started:.1f}s")

    status, _, _ = call("POST", api + "/api/analyze", {"url": "https://example.com/x/y/pull/1"})
    check("invalid PR URL is rejected with 400", status == 400, f"HTTP {status}")

    started = time.monotonic()
    status, headers, body = call("POST", api + "/api/analyze", {"url": HTTPIE})
    elapsed = time.monotonic() - started
    check("HTTPie #1327 analysis returns 200", status == 200, f"HTTP {status} in {elapsed:.1f}s")
    if status == 200:
        result = json.loads(body)
        stats = result["stats"]
        check("analyzed the pinned head commit", result["pr"]["head_sha"] == HEAD)
        check("graph has 956 functions and 876 call edges (as published)",
              stats["functions"] == 956 and stats["call_edges"] == 876,
              f"{stats['functions']} / {stats['call_edges']}")
        focus = next((c for c in result["changed"] if c["id"] == FOCUS), None)
        check(f"{FOCUS} reaches 21 callers incl. 13 tests (as published)",
              focus is not None and focus["affected_count"] == 21 and focus["test_count"] == 13,
              f"{focus and focus['affected_count']} / {focus and focus['test_count']}")
        check(f"selected tests include {FOCUS_TEST}", FOCUS_TEST in result["selected_tests"],
              f"{len(result['selected_tests'])} selected")
        check("no repository code or tests were executed", result["tests_executed"] is False)
        print(f"     timings: {stats.get('timings')} graph={stats.get('graph_source')}")
        if args.save_dir and not failures:
            save(Path(args.save_dir) / "httpie-1327.json", result)
    else:
        print("     " + body[:300].decode(errors="replace"))

    if args.save_dir and not failures:
        status, _, body = call("POST", api + "/api/analyze", {"url": REQUESTS})
        check("Requests #6644 analysis returns 200", status == 200, f"HTTP {status}")
        if status == 200:
            save(Path(args.save_dir) / "requests-6644.json", json.loads(body))

    if args.site:
        status, _, body = call("GET", args.site)
        check("front page loads", status == 200 and b"IMPACT" in body, f"HTTP {status}")

    print("All checks passed." if not failures else f"{failures} check(s) failed.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
