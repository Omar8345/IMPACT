"""Hosted, parse-only public PR analyzer for IMPACT (JSON API).

POST /api/analyze takes a public GitHub PR URL and answers synchronously with
the changed functions, every caller path found in FalkorDB, and the tests those
paths reach. Repository code and tests are never executed: files are read and
parsed with Python's `ast` module only.
"""
import os
import shutil
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
import sysconfig

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import github_pr
import graph
import review
import tools
from repo_parser import changed_functions, parse_diff, parse_repo

_BUNDLED_GIT = next((path for path in (
    Path(__file__).resolve().parent / "vendor" / "git" / "bin" / "git",
    Path(sysconfig.get_path("scripts")) / "git",
) if path.is_file() and os.access(path, os.X_OK)), None)
if _BUNDLED_GIT is not None and shutil.which("git") is None:
    os.environ["PATH"] = f"{_BUNDLED_GIT.parent}{os.pathsep}{os.environ.get('PATH', '')}"

ANALYSIS_TIMEOUT_SECONDS = float(os.getenv("IMPACT_ANALYSIS_TIMEOUT_SECONDS", "90"))
MAX_REPO_SIZE_KB = int(os.getenv("IMPACT_MAX_REPO_SIZE_KB", str(100 * 1024)))
MAX_REPOSITORY_BYTES = int(os.getenv("IMPACT_MAX_REPOSITORY_BYTES", str(100 * 1024 * 1024)))
MAX_PYTHON_FILES = int(os.getenv("IMPACT_MAX_PYTHON_FILES", "1500"))
MAX_FILE_BYTES = int(os.getenv("IMPACT_MAX_FILE_BYTES", str(2 * 1024 * 1024)))  # per .py file
MAX_PATHS_PER_FUNCTION = int(os.getenv("IMPACT_MAX_PATHS_PER_FUNCTION", "200"))
MAX_CHANGED_FUNCTIONS = int(os.getenv("IMPACT_MAX_CHANGED_FUNCTIONS", "50"))
HOPS = 4
RATE_LIMIT_MAX = int(os.getenv("IMPACT_RATE_LIMIT_MAX", "5"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("IMPACT_RATE_LIMIT_WINDOW_SECONDS", "600"))
# The hosting proxy appends the connecting client's address to X-Forwarded-For.
TRUSTED_PROXY_HOPS = int(os.getenv("IMPACT_TRUSTED_PROXY_HOPS", "1"))
CLEANUP_AFTER_HOURS = float(os.getenv("IMPACT_CLEANUP_AFTER_HOURS", "6"))
ALLOWED_ORIGINS = [origin.strip() for origin in os.getenv(
    "IMPACT_ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:8000,http://127.0.0.1:8000").split(",")
    if origin.strip()]

# Pinned sample PRs. Their graphs are kept in FalkorDB (see scripts/samples.py)
# so the demo skips the graph load; if a sample graph is missing the request
# still works through a temporary per-analysis graph.
SAMPLES = {
    "httpie-1327": {
        "label": "HTTPie PR #1327 (session cookies)",
        "url": "https://github.com/httpie/cli/pull/1327",
        "head_sha": "17ec3be6512919fafae4300083e03580d4a00ff2",
        "graph": graph.SAMPLE_PREFIX + "httpie_cli_1327",
    },
    "requests-6644": {
        "label": "Requests PR #6644 (adapter URL paths)",
        "url": "https://github.com/psf/requests/pull/6644",
        "head_sha": "60389df6d69ce833164696dcf36cbb43336d3426",
        "graph": graph.SAMPLE_PREFIX + "psf_requests_6644",
    },
}

app = FastAPI(title="IMPACT public PR analyzer", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS,
                   allow_methods=["GET", "POST"], allow_headers=["content-type"],
                   max_age=3600)

_busy = threading.Lock()
_rate_lock = threading.Lock()
_recent = defaultdict(deque)


class AnalyzeRequest(BaseModel):
    url: str = Field(max_length=200)


class AnalysisError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def client_ip(request):
    forwarded = request.headers.get("x-forwarded-for", "")
    parts = [part.strip() for part in forwarded.split(",") if part.strip()]
    if parts and TRUSTED_PROXY_HOPS > 0:
        return parts[-min(TRUSTED_PROXY_HOPS, len(parts))]
    return request.client.host if request.client else "unknown"


def _check_rate(ip, now=None):
    now = now if now is not None else time.time()
    with _rate_lock:
        window = _recent[ip]
        while window and now - window[0] > RATE_LIMIT_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= RATE_LIMIT_MAX:
            retry = int(RATE_LIMIT_WINDOW_SECONDS - (now - window[0])) + 1
            raise HTTPException(status_code=429, headers={"Retry-After": str(retry)},
                                detail=f"Too many analyses from this address. Try again in {retry}s.")
        window.append(now)
        if len(_recent) > 10000:  # keep memory bounded
            for key in [k for k, v in _recent.items() if not v]:
                del _recent[key]


def _check_deadline(deadline, stage):
    if time.monotonic() > deadline:
        raise AnalysisError(504, f"Analysis time limit ({int(ANALYSIS_TIMEOUT_SECONDS)}s) "
                                 f"reached while {stage}.")


def repository_limits(repo):
    """Reject oversized checkouts. Symlinks are skipped, never followed."""
    total_bytes = 0
    python_files = 0
    for path in repo.rglob("*"):
        if ".git" in path.parts or path.is_symlink() or not path.is_file():
            continue
        size = path.stat().st_size
        total_bytes += size
        if path.suffix == ".py":  # only Python files are read and parsed
            python_files += 1
            if size > MAX_FILE_BYTES:
                raise AnalysisError(413, "This repository has a Python file larger than the hosted limit.")
        if total_bytes > MAX_REPOSITORY_BYTES:
            raise AnalysisError(413, "This repository is larger than the hosted analysis limit.")
    if python_files > MAX_PYTHON_FILES:
        raise AnalysisError(413, "This repository has too many Python files for hosted analysis.")


def _sample_for(pr):
    for key, sample in SAMPLES.items():
        if sample["url"] == pr["url"] and sample["head_sha"] == pr["head_sha"]:
            return key, sample
    return None, None


def _sample_graph(db, sample, expected_functions):
    """Return the stored sample graph if it holds the expected graph, else None."""
    try:
        if sample["graph"] not in {n.decode() if isinstance(n, bytes) else n
                                   for n in db.list_graphs()}:
            return None
        g = db.select_graph(sample["graph"])
        count = g.query("MATCH (f:Function) RETURN count(f)").result_set[0][0]
        return g if count == expected_functions else None
    except Exception:
        return None


def result_json(pr, funcs, edges, changed, impacts, timings, graph_source):
    direct_tests = {tools.pytest_id(f.id) for f in changed if f.is_test}
    selected = sorted(set(review.selected_test_ids(impacts)) | direct_tests)
    affected_ids = {a["id"] for items in impacts.values() for a in items}
    items = []
    for f in changed:
        affected = impacts.get(f.id, [])
        items.append({
            "id": f.id, "file": f.file, "qualname": f.qualname,
            "start": f.start, "end": f.end, "is_test": f.is_test,
            "affected_count": len(affected),
            "test_count": sum(a["is_test"] for a in affected),
            "affected": affected[:MAX_PATHS_PER_FUNCTION],
            "truncated": len(affected) > MAX_PATHS_PER_FUNCTION,
        })
    return {
        "source": "live",
        "pr": {key: pr[key] for key in ("url", "owner", "repo", "number", "base_sha", "head_sha")},
        "stats": {"functions": len(funcs), "call_edges": len(edges),
                  "changed_functions": len(changed), "affected_functions": len(affected_ids),
                  "selected_tests": len(selected), "max_hops": HOPS,
                  "graph_source": graph_source, "timings": timings},
        "changed": items,
        "selected_tests": selected,
        "graph": review.graph_data(changed, impacts),
        "report_markdown": review.deterministic_report(changed, impacts),
        "tests_executed": False,
    }


def analyze(url):
    """Run one parse-only analysis and return the JSON-ready result."""
    started = time.monotonic()
    deadline = started + ANALYSIS_TIMEOUT_SECONDS
    timings = {}
    mark = started

    def lap(name):
        nonlocal mark
        now = time.monotonic()
        timings[name] = round(now - mark, 2)
        mark = now

    try:
        pr = github_pr.get_pr(url)
    except RuntimeError as exc:
        raise AnalysisError(404 if "HTTP 404" in str(exc) else 502, str(exc)) from exc
    if pr["private"]:
        raise AnalysisError(400, "Only public repositories can be analyzed.")
    if pr["repo_size_kb"] is not None and pr["repo_size_kb"] > MAX_REPO_SIZE_KB:
        raise AnalysisError(413, f"This repository is {pr['repo_size_kb'] // 1024} MB; "
                                 f"the hosted limit is {MAX_REPO_SIZE_KB // 1024} MB.")
    lap("github_api")

    # The clone lives in a temporary directory that is deleted when this block
    # exits, before any graph work starts.
    try:
        with github_pr.checkout_pr(pr, deadline=deadline) as (repo, diff):
            lap("checkout")
            repository_limits(repo)
            funcs, edges = parse_repo(repo)
            changed = changed_functions(funcs, parse_diff(diff))
            lap("parse")
    except TimeoutError as exc:
        raise AnalysisError(504, str(exc)) from exc
    except RuntimeError as exc:
        raise AnalysisError(502, str(exc)) from exc

    job_graph = None
    try:
        if not funcs:
            raise AnalysisError(422, "This PR does not contain a supported Python call graph.")
        if not changed:
            raise AnalysisError(422, "No changed Python function was found in this PR.")
        _check_deadline(deadline, "parsing")

        try:
            db = graph.client()
        except ConnectionError as exc:
            raise AnalysisError(503, "The graph database is unavailable right now.") from exc
        _, sample = _sample_for(pr)
        g = _sample_graph(db, sample, len(funcs)) if sample else None
        graph_source = "sample" if g is not None else "temporary"
        if g is None:
            job_graph = db.select_graph(graph.job_graph_name())
            graph.load(job_graph, funcs, edges)
            g = job_graph
        lap("graph_load")
        _check_deadline(deadline, "loading the graph")
        all_changed = len(changed)
        changed = changed[:MAX_CHANGED_FUNCTIONS]
        impacts = {}
        for f in changed:  # one query per function, each inside the deadline
            _check_deadline(deadline, "following caller paths")
            impacts.update(review.compute_impacts([f], HOPS, g))
        lap("queries")
        result = result_json(pr, funcs, edges, changed, impacts, timings, graph_source)
        result["stats"]["changed_functions_total"] = all_changed
        result["stats"]["changed_truncated"] = all_changed > len(changed)
        result["stats"]["elapsed_seconds"] = round(time.monotonic() - started, 2)
        return result
    finally:
        if job_graph is not None:
            try:
                job_graph.delete()
            except Exception:
                pass


@app.get("/")
def index():
    return {"service": "IMPACT public PR analyzer", "health": "/health",
            "samples": "/api/samples", "analyze": "POST /api/analyze {\"url\": ...}"}


@app.get("/health")
def health():
    try:
        ok = graph.ping()
    except Exception:
        ok = False
    git_available = shutil.which("git") is not None
    git_bundled = _BUNDLED_GIT is not None
    if not ok or not git_available:
        return JSONResponse({"status": "error",
                             "falkordb": "ok" if ok else "unreachable",
                             "git": "ok" if git_available else "unavailable",
                             "git_bundle": "present" if git_bundled else "missing"}, status_code=503)
    return {"status": "ok", "falkordb": "ok", "git": "ok", "git_bundle": "present"}


@app.get("/api/samples")
def samples():
    return [{"id": key, "label": s["label"], "url": s["url"], "head_sha": s["head_sha"]}
            for key, s in SAMPLES.items()]


@app.post("/api/analyze")
def create_analysis(request: AnalyzeRequest, http_request: Request):
    try:
        github_pr.parse_pr_url(request.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _check_rate(client_ip(http_request))
    if not _busy.acquire(blocking=False):
        raise HTTPException(status_code=429, headers={"Retry-After": "15"},
                            detail="The analyzer is busy with another PR. Try again shortly.")
    try:
        result = analyze(request.url)
    except AnalysisError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except Exception as exc:  # never leak internals such as hostnames or credentials
        raise HTTPException(status_code=500, detail="Analysis failed unexpectedly.") from exc
    finally:
        _busy.release()
    try:
        graph.cleanup_job_graphs(CLEANUP_AFTER_HOURS)
    except Exception:
        pass
    return result
