"use strict";

(() => {
  const PR_PATTERN = /^https:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\/pull\/(\d+)(?:\/(?:files|commits|checks)?)?\/?(?:[?#].*)?$/;
  const params = new URLSearchParams(window.location.search);
  const rawUrl = params.get("pr") || "";
  const status = document.querySelector("#analysis-status");
  const statusTitle = document.querySelector("#status-title");
  const statusDetail = document.querySelector("#status-detail");
  const results = document.querySelector("#analysis-results");
  const anotherForm = document.querySelector("#another-form");
  const anotherInput = document.querySelector("#another-url");
  const anotherStatus = document.querySelector("#another-status");
  const progressMessages = [
    ["Fetching pull request", "Reading the public PR metadata and changed files."],
    ["Building the call graph", "Parsing Python functions and their call edges."],
    ["Tracing affected paths", "Following callers to surface reachable functions and tests."],
  ];

  function normalizePr(value) {
    const match = PR_PATTERN.exec(value.trim());
    return match ? `https://github.com/${match[1]}/${match[2]}/pull/${match[3]}` : null;
  }

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = String(text);
    return element;
  }

  function displayStatus(title, detail, isError = false) {
    status.hidden = false;
    status.querySelector(".status-retry")?.remove();
    status.classList.toggle("is-error", isError);
    statusTitle.textContent = title;
    statusDetail.textContent = detail;
    status.querySelector(".status-spinner").hidden = isError;
  }

  async function fetchJson(url, options) {
    const response = await fetch(url, options);
    let body;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (!response.ok) {
      const message = body && typeof body.detail === "string"
        ? body.detail
        : `The analyzer returned HTTP ${response.status}.`;
      throw new Error(message);
    }
    if (!body) throw new Error("The analyzer returned an empty response.");
    return body;
  }

  function shortId(id) {
    const [file = "", name = ""] = String(id || "").split("::");
    return `${file.split("/").pop().replace(/\.py$/, "")}:${name}`;
  }

  function appendStats(stats, changed, tests) {
    const values = [
      ["Functions indexed", stats.functions],
      ["Call edges", stats.call_edges],
      ["Changed functions", stats.changed_functions_total ?? stats.changed_functions ?? changed.length],
      ["Affected functions", stats.affected_functions],
      ["Selected test targets", stats.selected_tests ?? tests.length],
    ].filter(([, value]) => value !== undefined && value !== null);
    const list = document.querySelector("#analysis-stats");
    list.replaceChildren();
    for (const [label, value] of values) {
      const item = node("div", "stat-card");
      item.append(node("dt", "", label), node("dd", "", Number(value).toLocaleString("en-US")));
      list.append(item);
    }
  }

  function appendChanged(changed) {
    const list = document.querySelector("#changed-list");
    list.replaceChildren();
    if (!changed.length) {
      list.append(node("li", "empty-result", "No changed Python functions were found."));
      return;
    }
    for (const fn of changed) {
      const item = node("li", "changed-item");
      const details = node("details", "changed-details");
      const summary = node("summary", "changed-summary");
      const name = node("span", "changed-name", fn.qualname || shortId(fn.id));
      const file = node("span", "changed-file", `${fn.file || fn.id?.split("::")[0] || "Python source"}:${fn.start ?? "?"}`);
      const badge = node("span", "changed-count", fn.is_test
        ? "test changed"
        : `${Number(fn.affected_count || 0)} callers · ${Number(fn.test_count || 0)} tests`);
      summary.append(name, file, badge);
      details.append(summary);
      details.append(node("p", "detail-copy", fn.is_test
        ? "This test changed directly and is included as a changed function."
        : `${Number(fn.affected_count || 0)} affected caller paths; ${Number(fn.test_count || 0)} test targets reach this function.`));
      item.append(details);
      list.append(item);
    }
  }

  function appendCallGraph(changed) {
    const container = document.querySelector("#call-graph-list");
    container.replaceChildren();
    let totalPaths = 0;
    for (const fn of changed) {
      const affected = Array.isArray(fn.affected) ? fn.affected : [];
      if (!affected.length) continue;
      const group = node("section", "graph-group");
      const heading = node("h4", "", fn.qualname || shortId(fn.id));
      group.append(heading);
      const list = node("ol", "graph-paths");
      for (const result of affected.slice(0, 60)) {
        const path = Array.isArray(result.path) ? result.path : [];
        if (!path.length) continue;
        const item = node("li", result.is_test ? "graph-path is-test-path" : "graph-path");
        item.append(node("span", "path-meta", `${result.hops ?? Math.max(0, path.length - 1)} hop${result.hops === 1 ? "" : "s"}${result.is_test ? " · test" : ""}`));
        const route = node("span", "path-route");
        path.forEach((id, index) => {
          if (index) route.append(node("span", "path-arrow", "→"));
          const part = node("span", "path-node", shortId(id));
          part.title = String(id);
          route.append(part);
        });
        item.append(route);
        list.append(item);
        totalPaths += 1;
      }
      if (list.childElementCount) group.append(list);
      container.append(group);
    }
    if (!totalPaths) {
      container.append(node("p", "empty-result", "No affected caller paths were found for the changed functions."));
    }
  }

  function appendTests(tests) {
    const list = document.querySelector("#test-list");
    list.replaceChildren();
    if (!tests.length) {
      list.append(node("li", "empty-result", "No tests reach the changed functions within the graph search depth."));
      return;
    }
    for (const test of tests) list.append(node("li", "test-target", test));
  }

  function setRiskSummary(stats, changed, tests) {
    const affected = Number(stats.affected_functions ??
      changed.reduce((sum, fn) => sum + Number(fn.affected_count || 0), 0));
    const selected = tests.length;
    const level = affected >= 25 || selected >= 10 ? "Broad"
      : affected >= 8 || selected >= 4 ? "Moderate" : "Contained";
    const risk = document.querySelector("#risk-summary");
    risk.dataset.level = level.toLowerCase();
    document.querySelector("#risk-level").textContent = `${level} reach`;
    document.querySelector("#risk-copy").textContent =
      `The graph found ${affected.toLocaleString("en-US")} affected functions and ${selected.toLocaleString("en-US")} selected test targets across ${changed.length.toLocaleString("en-US")} changed functions. This describes code reach, not bug likelihood or severity.`;
  }

  function render(result, { saved = false, reason = "" } = {}) {
    const pr = result.pr || {};
    const stats = result.stats || {};
    const changed = Array.isArray(result.changed) ? result.changed : [];
    const tests = Array.isArray(result.selected_tests) ? result.selected_tests : [];
    const title = pr.owner && pr.repo && pr.number
      ? `${pr.owner}/${pr.repo} #${pr.number}`
      : "Pull request result";

    document.title = `${title} · IMPACT`;
    document.querySelector("#result-title").textContent = title;
    const source = document.querySelector("#result-source");
    source.textContent = saved ? "SAVED RESULT · NOT LIVE" : "LIVE ANALYSIS";
    source.classList.toggle("saved", saved);
    document.querySelector("#result-commit").textContent = pr.head_sha
      ? `Commit ${String(pr.head_sha).slice(0, 12)}`
      : "";

    const notice = document.querySelector("#saved-notice");
    notice.hidden = !saved;
    if (saved) {
      const date = result.saved_at ? new Date(result.saved_at).toLocaleDateString() : "previously";
      notice.textContent = `Captured ${date}.${reason ? ` The live request failed: ${reason}` : " This is not a live analysis."}`;
    }

    appendStats(stats, changed, tests);
    appendChanged(changed);
    appendCallGraph(changed);
    appendTests(tests);
    setRiskSummary(stats, changed, tests);
    document.querySelector("#raw-json-content").textContent = JSON.stringify(result, null, 2);

    status.hidden = true;
    results.hidden = false;
    results.focus({ preventScroll: true });
    results.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  async function showSaved(url, liveFailure) {
    try {
      const manifest = await fetchJson("/saved/manifest.json");
      const sample = Array.isArray(manifest.samples)
        ? manifest.samples.find((entry) => normalizePr(entry.url) === url)
        : null;
      if (!sample || typeof sample.file !== "string" || !/^[a-z0-9-]+\.json$/.test(sample.file)) {
        return false;
      }
      const result = await fetchJson(`/saved/${encodeURIComponent(sample.file)}`);
      render(result, { saved: true, reason: liveFailure });
      return true;
    } catch {
      return false;
    }
  }

  async function analyze(url) {
    let progressIndex = 0;
    displayStatus(progressMessages[0][0], progressMessages[0][1]);
    const progressTimer = setInterval(() => {
      progressIndex = Math.min(progressIndex + 1, progressMessages.length - 1);
      displayStatus(progressMessages[progressIndex][0], progressMessages[progressIndex][1]);
    }, 5000);

    try {
      const result = await fetchJson("/api/analyze", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ url }),
      });
      render(result);
    } catch (error) {
      const message = error instanceof Error ? error.message : "The live analysis failed.";
      if (!(await showSaved(url, message))) {
        displayStatus("Live analysis unavailable", `${message} No saved result is available for this PR.`, true);
        const retry = node("button", "button button-primary status-retry", "Retry analysis");
        retry.type = "button";
        retry.addEventListener("click", () => analyze(url));
        status.append(retry);
      }
    } finally {
      clearInterval(progressTimer);
    }
  }

  anotherForm.addEventListener("submit", (event) => {
    const url = normalizePr(anotherInput.value);
    if (!url) {
      event.preventDefault();
      anotherInput.setAttribute("aria-invalid", "true");
      anotherStatus.textContent = "Enter a valid public GitHub pull request URL.";
      anotherInput.focus();
      return;
    }
    anotherInput.removeAttribute("aria-invalid");
    anotherInput.value = url;
    anotherStatus.textContent = "";
  });
  anotherInput.addEventListener("input", () => {
    anotherInput.removeAttribute("aria-invalid");
    anotherStatus.textContent = "";
  });

  const prUrl = normalizePr(rawUrl);
  anotherInput.value = rawUrl;
  if (!prUrl) {
    displayStatus("Add a public pull request URL", "Use a link such as https://github.com/owner/repo/pull/123.", true);
    status.querySelector(".status-spinner").hidden = true;
  } else {
    analyze(prUrl);
  }
})();
