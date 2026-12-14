import os
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import graph
import hosted_app
from repo_parser import parse_repo

PR = {"owner": "owner", "repo": "repo", "number": 1,
      "url": "https://github.com/owner/repo/pull/1",
      "base_sha": "b" * 40, "head_sha": "a" * 40, "base_ref": "main",
      "repo_size_kb": 10, "private": False}
DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
 def changed():
-    return 1
+    return 2
"""


def fake_request(forwarded=None, host="10.0.0.1"):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host))


def chat_request(pr_url=None):
    return hosted_app.ChatRequest(
        pr=pr_url or PR["url"],
        messages=[hosted_app.ChatMessage(role="user", content="Which change is riskiest?")],
        analysis={
            "pr": {"url": PR["url"], "owner": "owner", "repo": "repo", "number": 1},
            "stats": {"changed_functions": 1, "affected_functions": 2, "selected_tests": 1},
            "changed": [{
                "id": "app.py::changed", "file": "app.py", "qualname": "changed",
                "affected_count": 1, "test_count": 1,
                "affected": [{
                    "id": "tests/test_app.py::test_changed", "hops": 1, "is_test": True,
                    "path": ["tests/test_app.py::test_changed", "app.py::changed"],
                }],
            }],
            "selected_tests": ["tests/test_app.py::test_changed"],
        },
    )


class HostedAnalyzerTests(unittest.TestCase):
    def setUp(self):
        hosted_app._recent.clear()
        hosted_app._chat_recent.clear()
        self.checkouts = []

    def fake_checkout(self, files):
        @contextmanager
        def checkout(pr, deadline=None):
            with tempfile.TemporaryDirectory() as directory:
                repo = Path(directory)
                for name, text in files.items():
                    (repo / name).write_text(text, encoding="utf-8")
                self.checkouts.append(repo)
                yield repo, DIFF
        return checkout

    def test_url_validation_rejects_non_public_pr_urls(self):
        request = hosted_app.AnalyzeRequest(url="https://example.test/repo.git")
        with self.assertRaises(hosted_app.HTTPException) as error:
            hosted_app.create_analysis(request, fake_request())
        self.assertEqual(error.exception.status_code, 400)

    def test_client_ip_uses_rightmost_forwarded_entry(self):
        self.assertEqual(hosted_app.client_ip(fake_request("1.1.1.1, 9.9.9.9")), "9.9.9.9")
        self.assertEqual(hosted_app.client_ip(fake_request()), "10.0.0.1")

    def test_spoofed_forwarded_prefix_does_not_bypass_rate_limit(self):
        for i in range(hosted_app.RATE_LIMIT_MAX):
            hosted_app._check_rate(hosted_app.client_ip(fake_request(f"6.6.6.{i}, 9.9.9.9")))
        with self.assertRaises(hosted_app.HTTPException) as error:
            hosted_app._check_rate(hosted_app.client_ip(fake_request("7.7.7.7, 9.9.9.9")))
        self.assertEqual(error.exception.status_code, 429)
        hosted_app._check_rate("8.8.8.8")  # other visitors are unaffected

    def test_rate_window_expires(self):
        now = time.time()
        for _ in range(hosted_app.RATE_LIMIT_MAX):
            hosted_app._check_rate("1.2.3.4", now)
        hosted_app._check_rate("1.2.3.4", now + hosted_app.RATE_LIMIT_WINDOW_SECONDS + 1)

    def test_chat_uses_only_sanitized_pr_analysis_context(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
             patch.object(hosted_app.review, "_openrouter_chat",
                          return_value={"content": "Review the changed function first."}) as chat:
            result = hosted_app.create_chat(chat_request(), fake_request())

        self.assertEqual(result, {"reply": "Review the changed function first."})
        messages = chat.call_args.args[0]
        self.assertEqual(chat.call_args.kwargs, {"tool_choice": "none", "max_tokens": 1600})
        self.assertIn("Untrusted PR analysis JSON", messages[1]["content"])
        self.assertIn("tests/test_app.py::test_changed", messages[1]["content"])
        self.assertEqual(messages[-1], {"role": "user", "content": "Which change is riskiest?"})

    def test_chat_accepts_long_assistant_history_for_followup_questions(self):
        request = chat_request()
        request.messages.insert(0, hosted_app.ChatMessage(role="assistant", content="x" * 2000))
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
             patch.object(hosted_app.review, "_openrouter_chat",
                          return_value={"content": "Run the selected test first."}) as chat:
            result = hosted_app.create_chat(request, fake_request())

        self.assertEqual(result, {"reply": "Run the selected test first."})
        self.assertEqual(len(chat.call_args.args[0][-2]["content"]), 2000)

    def test_chat_requires_a_configured_openrouter_key(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}), \
             patch.object(hosted_app.review, "_openrouter_chat") as chat:
            with self.assertRaises(hosted_app.HTTPException) as error:
                hosted_app.create_chat(chat_request(), fake_request())
        self.assertEqual(error.exception.status_code, 503)
        chat.assert_not_called()

    def test_chat_rejects_analysis_for_a_different_pr(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
             patch.object(hosted_app.review, "_openrouter_chat") as chat:
            with self.assertRaises(hosted_app.HTTPException) as error:
                hosted_app.create_chat(chat_request("https://github.com/other/repo/pull/2"),
                                       fake_request())
        self.assertEqual(error.exception.status_code, 400)
        chat.assert_not_called()

    def test_chat_maps_provider_errors_without_leaking_details(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
             patch.object(hosted_app.review, "_openrouter_chat",
                          side_effect=RuntimeError("provider returned a private detail")):
            with self.assertRaises(hosted_app.HTTPException) as error:
                hosted_app.create_chat(chat_request(), fake_request())
        self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn("private detail", error.exception.detail)

    def test_chat_rate_limit_is_separate_from_analysis_limit(self):
        for _ in range(hosted_app.CHAT_RATE_LIMIT_MAX):
            hosted_app._check_chat_rate("1.2.3.4")
        with self.assertRaises(hosted_app.HTTPException) as error:
            hosted_app._check_chat_rate("1.2.3.4")
        self.assertEqual(error.exception.status_code, 429)
        hosted_app._check_rate("1.2.3.4")

    def test_analysis_uses_temporary_graph_and_never_runs_tests(self):
        db = MagicMock()
        db.list_graphs.return_value = []
        job_graph = Mock()
        db.select_graph.return_value = job_graph
        loads = []

        def load(g, funcs, edges):
            # the clone must already be gone when graph work starts
            loads.append(all(not repo.exists() for repo in self.checkouts))

        with patch.object(hosted_app.github_pr, "get_pr", return_value=PR), \
             patch.object(hosted_app.github_pr, "checkout_pr",
                          self.fake_checkout({"app.py": "def changed():\n    return 2\n\n"
                                                        "def caller():\n    return changed()\n"})), \
             patch.object(hosted_app.graph, "client", return_value=db), \
             patch.object(hosted_app.graph, "load", side_effect=load), \
             patch.object(hosted_app.review, "compute_impacts",
                          return_value={"app.py::changed": [
                              {"id": "app.py::caller", "is_test": False, "hops": 1,
                               "path": ["app.py::caller", "app.py::changed"]}]}) as impacts, \
             patch.object(hosted_app.review, "run_selected_tests",
                          side_effect=AssertionError("tests must never run")):
            result = hosted_app.analyze(PR["url"])

        self.assertEqual(loads, [True])
        self.assertIs(impacts.call_args.args[2], job_graph)
        self.assertTrue(graph.JOB_GRAPH.fullmatch(db.select_graph.call_args.args[0]))
        job_graph.delete.assert_called_once()
        self.assertFalse(result["tests_executed"])
        self.assertEqual(result["stats"]["graph_source"], "temporary")
        self.assertEqual(result["changed"][0]["id"], "app.py::changed")
        self.assertEqual(result["changed"][0]["affected_count"], 1)
        self.assertIn("nodes", result["graph"])
        self.assertNotIn("password", repr(result).lower())

    def test_oversized_repository_is_rejected_before_cloning(self):
        big = dict(PR, repo_size_kb=hosted_app.MAX_REPO_SIZE_KB + 1)
        checkout = Mock()
        with patch.object(hosted_app.github_pr, "get_pr", return_value=big), \
             patch.object(hosted_app.github_pr, "checkout_pr", checkout):
            with self.assertRaises(hosted_app.AnalysisError) as error:
                hosted_app.analyze(PR["url"])
        self.assertEqual(error.exception.status, 413)
        checkout.assert_not_called()

    def test_private_repository_is_rejected(self):
        with patch.object(hosted_app.github_pr, "get_pr", return_value=dict(PR, private=True)):
            with self.assertRaises(hosted_app.AnalysisError) as error:
                hosted_app.analyze(PR["url"])
        self.assertEqual(error.exception.status, 400)

    def test_checkout_timeout_maps_to_504(self):
        @contextmanager
        def slow(pr, deadline=None):
            raise TimeoutError("Analysis time limit reached during checkout.")
            yield
        with patch.object(hosted_app.github_pr, "get_pr", return_value=PR), \
             patch.object(hosted_app.github_pr, "checkout_pr", slow):
            with self.assertRaises(hosted_app.AnalysisError) as error:
                hosted_app.analyze(PR["url"])
        self.assertEqual(error.exception.status, 504)

    def test_stored_sample_graph_is_reused_when_counts_match(self):
        sample = dict(PR, url=hosted_app.SAMPLES["httpie-1327"]["url"],
                      head_sha=hosted_app.SAMPLES["httpie-1327"]["head_sha"])
        db = MagicMock()
        db.list_graphs.return_value = [hosted_app.SAMPLES["httpie-1327"]["graph"].encode()]
        sample_graph = Mock()
        sample_graph.query.return_value.result_set = [[1]]
        db.select_graph.return_value = sample_graph
        with patch.object(hosted_app.github_pr, "get_pr", return_value=sample), \
             patch.object(hosted_app.github_pr, "checkout_pr",
                          self.fake_checkout({"app.py": "def changed():\n    return 2\n"})), \
             patch.object(hosted_app.graph, "client", return_value=db), \
             patch.object(hosted_app.graph, "load") as load, \
             patch.object(hosted_app.review, "compute_impacts",
                          return_value={"app.py::changed": []}):
            result = hosted_app.analyze(sample["url"])
        load.assert_not_called()
        sample_graph.delete.assert_not_called()
        self.assertEqual(result["stats"]["graph_source"], "sample")

    def test_busy_analyzer_returns_429(self):
        hosted_app._busy.acquire()
        try:
            with self.assertRaises(hosted_app.HTTPException) as error:
                hosted_app.create_analysis(
                    hosted_app.AnalyzeRequest(url="https://github.com/o/r/pull/1"), fake_request())
        finally:
            hosted_app._busy.release()
        self.assertEqual(error.exception.status_code, 429)

    def test_unexpected_errors_do_not_leak_details(self):
        with patch.object(hosted_app, "analyze", side_effect=Exception("host=secret.example")), \
             patch.object(hosted_app.graph, "cleanup_job_graphs"):
            with self.assertRaises(hosted_app.HTTPException) as error:
                hosted_app.create_analysis(
                    hosted_app.AnalyzeRequest(url="https://github.com/o/r/pull/1"), fake_request())
        self.assertEqual(error.exception.status_code, 500)
        self.assertNotIn("secret", error.exception.detail)

    def test_health_reports_falkordb_failure(self):
        with patch.object(hosted_app.graph, "ping", side_effect=ConnectionError("down")):
            response = hosted_app.health()
        self.assertEqual(response.status_code, 503)
        with patch.object(hosted_app.graph, "ping", return_value=True), \
             patch.object(hosted_app.shutil, "which", return_value="/usr/bin/git"):
            self.assertEqual(hosted_app.health(),
                             {"status": "ok", "falkordb": "ok", "git": "ok",
                              "git_bundle": "present"})
        with patch.object(hosted_app.graph, "ping", return_value=True), \
             patch.object(hosted_app.shutil, "which", return_value=None):
            response = hosted_app.health()
        self.assertEqual(response.status_code, 503)
        self.assertIn(b'"git":"unavailable"', response.body)

    def test_changed_functions_are_capped(self):
        many = "".join(f"def f{i}():\n    return {i}\n" for i in range(5))
        diff = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,10 +1,10 @@\n" + \
            "".join(f"-def f{i}():\n-    return 0\n+def f{i}():\n+    return {i}\n" for i in range(5))

        @contextmanager
        def checkout(pr, deadline=None):
            with tempfile.TemporaryDirectory() as directory:
                (Path(directory) / "app.py").write_text(many, encoding="utf-8")
                yield Path(directory), diff
        db = MagicMock()
        db.list_graphs.return_value = []
        with patch.object(hosted_app, "MAX_CHANGED_FUNCTIONS", 2), \
             patch.object(hosted_app.github_pr, "get_pr", return_value=PR), \
             patch.object(hosted_app.github_pr, "checkout_pr", checkout), \
             patch.object(hosted_app.graph, "client", return_value=db), \
             patch.object(hosted_app.graph, "load"), \
             patch.object(hosted_app.review, "compute_impacts",
                          side_effect=lambda fs, hops, g: {f.id: [] for f in fs}) as impacts:
            result = hosted_app.analyze(PR["url"])
        self.assertEqual(impacts.call_count, 2)
        self.assertEqual(result["stats"]["changed_functions_total"], 5)
        self.assertTrue(result["stats"]["changed_truncated"])

    def test_large_non_python_files_are_allowed_but_large_python_is_not(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(hosted_app, "MAX_FILE_BYTES", 100):
            repo = Path(directory)
            (repo / "logo.ai").write_bytes(b"x" * 500)
            hosted_app.repository_limits(repo)
            (repo / "big.py").write_text("x = 1\n" * 50, encoding="utf-8")
            with self.assertRaises(hosted_app.AnalysisError) as error:
                hosted_app.repository_limits(repo)
        self.assertEqual(error.exception.status, 413)


class GraphMaintenanceTests(unittest.TestCase):
    def test_cleanup_deletes_only_old_job_graphs(self):
        now = 2_000_000_000
        old_job = f"impact_job_{now - 10 * 3600}_deadbeef"
        new_job = f"impact_job_{now - 600}_cafef00d"
        names = [old_job, new_job, "impact_sample_httpie_cli_1327", graph.HEALTH_GRAPH,
                 "pr_impact", "impact_job_not_a_time"]
        db = MagicMock()
        db.list_graphs.return_value = [n.encode() for n in names]
        deleted = graph.cleanup_job_graphs(6, db=db, now=now)
        self.assertEqual(deleted, [old_job])
        db.select_graph.assert_called_once_with(old_job)

    def test_parser_skips_symlinks_outside_checkout(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as repo:
            secret = Path(outside) / "secret.py"
            secret.write_text("def leaked():\n    pass\n", encoding="utf-8")
            (Path(repo) / "app.py").write_text("def ok():\n    pass\n", encoding="utf-8")
            os.symlink(secret, Path(repo) / "link.py")
            os.symlink(outside, Path(repo) / "linked_dir")
            os.symlink(".", Path(repo) / "loop")  # must not recurse forever
            funcs, _ = parse_repo(repo)
            hosted_app.repository_limits(Path(repo))
        self.assertEqual([f.id for f in funcs], ["app.py::ok"])


if __name__ == "__main__":
    unittest.main()
