#!/usr/bin/env python3
"""Check the stored sample graphs and rebuild any that are missing or stale.

The hosted API works without them (it falls back to a temporary graph), but a
stored sample graph skips the graph-load step for the demo PRs. The FalkorDB
free tier deletes idle instances, so run this after recreating the database:

    python scripts/samples.py            # rebuild only what is missing
    python scripts/samples.py --check    # report only, change nothing
    python scripts/samples.py --force    # rebuild every sample
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import github_pr  # noqa: E402
import graph  # noqa: E402
import hosted_app  # noqa: E402
from repo_parser import parse_repo  # noqa: E402


def stored_count(db, name):
    names = {n.decode() if isinstance(n, bytes) else n for n in db.list_graphs()}
    if name not in names:
        return None
    return db.select_graph(name).query("MATCH (f:Function) RETURN count(f)").result_set[0][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report only")
    parser.add_argument("--force", action="store_true", help="rebuild every sample graph")
    args = parser.parse_args()
    db = graph.client()
    failed = False
    for key, sample in hosted_app.SAMPLES.items():
        pr = github_pr.get_pr(sample["url"])
        if pr["head_sha"] != sample["head_sha"]:
            print(f"{key}: PR head moved to {pr['head_sha'][:12]}; update SAMPLES first.")
            failed = True
            continue
        with github_pr.checkout_pr(pr) as (repo, _diff):
            funcs, edges = parse_repo(repo)
        count = stored_count(db, sample["graph"])
        if count == len(funcs) and not args.force:
            print(f"{key}: OK ({count} functions in {sample['graph']})")
            continue
        state = "missing" if count is None else f"stale ({count} != {len(funcs)})"
        if args.check:
            print(f"{key}: {state}")
            failed = True
            continue
        graph.load(db.select_graph(sample["graph"]), funcs, edges)
        print(f"{key}: rebuilt {sample['graph']} ({len(funcs)} functions, "
              f"{len(edges)} call edges; was {state if not args.force else 'forced'})")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
