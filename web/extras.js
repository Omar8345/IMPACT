"use strict";
(() => {
  const $ = (s) => document.querySelector(s);
  const polish = () => {
    document.querySelectorAll(".test-target:not([data-p])").forEach((el) => {
      const t = el.textContent.trim(), i = t.indexOf("::");
      el.dataset.p = "1";
      if (i < 0) return;
      const f = document.createElement("span"), n = document.createElement("span");
      f.className = "tf"; n.className = "tn"; f.textContent = t.slice(0, i);
      t.slice(i + 2).split(/(?<=_)/).forEach((p) => n.append(p, document.createElement("wbr")));
      el.replaceChildren(f, n);
    });
    document.querySelectorAll(".test-list:not([data-c]),.changed-list:not([data-c])").forEach((list) => {
      const n = list.children.length;
      if (!n) return;
      list.dataset.c = "1";
      if (n <= 8) return;
      list.classList.add("is-collapsed");
      const b = document.createElement("button");
      b.type = "button"; b.className = "button more-btn"; b.textContent = `Show all ${n}`; b.setAttribute("aria-expanded", "false");
      b.addEventListener("click", () => {
        const col = list.classList.toggle("is-collapsed");
        b.textContent = col ? `Show all ${n}` : "Show fewer"; b.setAttribute("aria-expanded", String(!col));
      });
      list.after(b);
    });
  };
  let raf = 0;
  new MutationObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(polish); }).observe(document.body, { childList: true, subtree: true });
  polish();

  const pr = new URLSearchParams(location.search).get("pr");
  const fab = document.createElement("button");
  fab.type = "button"; fab.className = "chat-fab button button-primary"; fab.setAttribute("aria-expanded", "false"); fab.setAttribute("aria-controls", "chat");
  fab.textContent = "✦ Ask about this PR";
  const box = document.createElement("section");
  box.id = "chat"; box.className = "chat"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Ask IMPACT about this pull request");
  box.innerHTML = '<header class="chat-head"><b>Ask IMPACT</b><button type="button" class="chat-x" aria-label="Close chat">✕</button></header><div class="chat-log" aria-live="polite"></div><div class="chat-chips"></div><form class="chat-form"><label class="visually-hidden" for="chat-in">Your question</label><input id="chat-in" autocomplete="off" maxlength="500" placeholder="Ask about risk, callers, or tests…"><button class="button button-primary" type="submit">Send</button></form>';
  document.body.append(fab, box);
  const log = $(".chat-log"), input = $("#chat-in"), form = $(".chat-form"), chips = $(".chat-chips");
  const history = [];
  const say = (who, text) => { const m = document.createElement("div"); m.className = "msg " + who; m.textContent = text; log.append(m); log.scrollTop = log.scrollHeight; return m; };
  const toggle = (open) => {
    box.classList.toggle("open", open); fab.setAttribute("aria-expanded", String(open));
    if (open) { if (!log.children.length) say("a", "Hi! I can explain what this PR touches, which change is riskiest, and which tests to run first."); input.focus(); } else fab.focus();
  };
  fab.addEventListener("click", () => toggle(!box.classList.contains("open")));
  $(".chat-x").addEventListener("click", () => toggle(false));
  box.addEventListener("keydown", (e) => { if (e.key === "Escape") toggle(false); });
  ["Which change is riskiest?", "Which tests should I run first?", "Explain the longest call path"].forEach((q) => {
    const c = document.createElement("button"); c.type = "button"; c.className = "sample-button"; c.textContent = q;
    c.addEventListener("click", () => ask(q)); chips.append(c);
  });
  const context = () => { try { const t = $(".raw-json pre"); return t ? JSON.parse(t.textContent) : null; } catch { return null; } };
  let busy = false;
  async function ask(q) {
    q = q.trim();
    if (!q || busy) return;
    busy = true; chips.hidden = true; input.value = ""; say("u", q); history.push({ role: "user", content: q });
    const wait = say("a", "Thinking…"); wait.classList.add("wait");
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 70000);
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, signal: ctl.signal, body: JSON.stringify({ pr, messages: history.slice(-8), analysis: context() }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error([404, 405, 501, 503].includes(r.status) ? "Chat isn't enabled on this deployment yet." : d.detail || "Something went wrong. Try again.");
      wait.textContent = d.reply || "I couldn't produce an answer."; wait.classList.remove("wait"); history.push({ role: "assistant", content: wait.textContent });
    } catch (e) {
      wait.textContent = e.name === "AbortError" ? "That took too long. Try a shorter question." : e.message; wait.classList.remove("wait"); wait.classList.add("err"); history.pop();
    } finally { clearTimeout(timer); busy = false; log.scrollTop = log.scrollHeight; input.focus(); }
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); ask(input.value); });
})();
