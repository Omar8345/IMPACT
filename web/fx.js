"use strict";
(() => {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (s) => document.querySelector(s);
  const bar = $("#progress");
  if (bar) addEventListener("scroll", () => {
    const h = document.documentElement;
    bar.style.transform = `scaleX(${scrollY / Math.max(1, h.scrollHeight - innerHeight)})`;
  }, { passive: true });

  document.querySelectorAll(".card").forEach((c) => c.addEventListener("pointermove", (e) => {
    const r = c.getBoundingClientRect();
    c.style.setProperty("--mx", `${e.clientX - r.left}px`);
    c.style.setProperty("--my", `${e.clientY - r.top}px`);
  }));

  const counters = [...document.querySelectorAll("[data-count]")];
  function observeCounters() {
    if (reduce || !("IntersectionObserver" in window)) {
      counters.forEach(count);
      return;
    }
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { count(e.target); io.unobserve(e.target); }
    }), { threshold: 0.6 });
    counters.forEach((c) => io.observe(c));
  }

  fetch("/saved/httpie-1327.json").then((r) => (r.ok ? r.json() : null)).then((d) => {
    const s = d && d.stats;
    if (!s) return;
    const sid = (id) => { const [f = "", n = ""] = String(id).split("::"); return `${f.split("/").pop().replace(/\.py$/, "")}:${n}`; };
    const hit = (d.changed || []).flatMap((c) => c.affected || []).filter((a) => a.is_test && a.path && a.path.length > 2 && a.path.length <= 5)[0];
    const mp = $("#mock-path");
    if (hit && mp) { mp.textContent = `TEST PATH · ${hit.path.map(sid).join(" → ")} · ${hit.hops} hops`; }
    [s.functions, s.call_edges, s.changed_functions, s.affected_functions, s.selected_tests]
      .forEach((v, i) => { if (Number.isFinite(v) && counters[i]) counters[i].dataset.count = v; });
    const risk = $("#mock-risk");
    if (risk) {
      const reach = s.affected_functions >= 25 || s.selected_tests >= 10 ? "Broad"
        : s.affected_functions >= 8 || s.selected_tests >= 4 ? "Moderate" : "Contained";
      risk.textContent = `${reach.toUpperCase()} REACH`;
      risk.dataset.level = reach.toLowerCase();
    }
  }).catch(() => {}).finally(observeCounters);
  const count = (el) => {
    const to = Number(el.dataset.count), t0 = performance.now();
    if (reduce) { el.textContent = to.toLocaleString("en-US"); return; }
    const tick = (t) => {
      const p = Math.min(1, (t - t0) / 1100);
      el.textContent = Math.round(to * (1 - (1 - p) ** 3)).toLocaleString("en-US");
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  const host = $("#hero-graph"), out = $("#readout");
  if (!host) return;
  const NS = "http://www.w3.org/2000/svg";
  const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const N = [[210,36,"main"],[80,90,"cli.run"],[340,90,"Session.request"],[150,150,"parse_args"],[260,165,"send"],[60,225,"load_cfg"],[190,235,"request_url"],[330,240,"adapter"],[110,312,"test_args",1],[250,312,"test_url",1],[370,318,"test_send",1]];
  const E = [[0,1],[0,2],[1,3],[2,4],[3,5],[3,6],[4,6],[4,7],[6,9],[3,8],[7,10],[5,8]];
  const svg = mk("svg", { viewBox: "0 0 420 345", "aria-hidden": "true" });
  host.append(svg);
  const edges = E.map(([a, b]) => {
    const l = mk("line", { x1: N[a][0], y1: N[a][1], x2: N[b][0], y2: N[b][1], class: "ge" });
    svg.append(l);
    return l;
  });
  const nodes = N.map(([x, y, name, t], i) => {
    const g = mk("g", { tabindex: "0", role: "button", "aria-label": `Set ${name} as the changed function` });
    const c = mk("circle", { cx: x, cy: y, r: 9, class: "gn" + (t ? " test" : "") });
    const tx = mk("text", { x, y: y + 23, class: "lab", "text-anchor": "middle" });
    tx.textContent = name;
    g.append(c, tx);
    g.addEventListener("pointerenter", () => { if (i !== cur) fire(i); });
    g.addEventListener("click", () => fire(i));
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fire(i); } });
    svg.append(g);
    return { c };
  });
  const adj = N.map(() => []);
  E.forEach(([a, b]) => { adj[a].push(b); adj[b].push(a); });
  const order = [6, 3, 4, 2];
  let cur = -1, timers = [], step = 0;

  function fire(root) {
    timers.forEach(clearTimeout);
    timers = [];
    cur = root;
    const hop = N.map(() => -1);
    hop[root] = 0;
    const q = [root];
    for (let i = 0; i < q.length; i++) {
      for (const n of adj[q[i]]) if (hop[n] < 0 && hop[q[i]] < 4) { hop[n] = hop[q[i]] + 1; q.push(n); }
    }
    nodes.forEach(({ c }) => c.classList.remove("lit", "root"));
    edges.forEach((l) => l.classList.remove("lit"));
    svg.querySelectorAll(".ring").forEach((r) => r.remove());
    const after = (ms, fn) => (reduce ? fn() : timers.push(setTimeout(fn, ms)));
    svg.append(mk("circle", { cx: N[root][0], cy: N[root][1], r: 9, class: "ring" }));
    nodes[root].c.classList.add("root");
    q.forEach((i) => after(hop[i] * 420, () => nodes[i].c.classList.add("lit")));
    E.forEach(([a, b], k) => {
      if (hop[a] >= 0 && hop[b] >= 0) after(Math.max(hop[a], hop[b]) * 420, () => edges[k].classList.add("lit"));
    });
    const fns = q.filter((i) => i !== root && !N[i][3]).length;
    const tests = q.filter((i) => N[i][3]).length;
    const far = Math.max(...hop);
    out.innerHTML = `<b>${N[root][2]}</b> changed → <b>${fns}</b> functions · <b>${tests}</b> tests · ${far} hops<br>Hover a node to change it.`;
    if (!reduce) after(far * 420 + 3200, () => fire(order[++step % order.length]));
  }
  fire(order[0]);
})();
