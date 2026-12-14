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
  box.id = "chat"; box.className = "chat"; box.setAttribute("role", "dialog"); box.setAttribute("aria-labelledby", "chat-title");
  box.innerHTML = '<header class="chat-head"><div class="chat-heading"><span class="chat-mark" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 2.5 14.7 9.3 21.5 12l-6.8 2.7L12 21.5l-2.7-6.8L2.5 12l6.8-2.7L12 2.5Z"/></svg></span><div><b id="chat-title">Ask IMPACT</b><span>PR analysis, made clear.</span></div></div><button type="button" class="chat-x" aria-label="Close chat">×</button></header><div class="chat-context"><span class="chat-context-dot" aria-hidden="true"></span><span>Grounded in this PR’s analysis</span></div><div class="chat-log" aria-live="polite" aria-relevant="additions text"></div><div class="chat-chips" aria-label="Suggested questions"></div><form class="chat-form"><label class="visually-hidden" for="chat-in">Your question</label><textarea id="chat-in" rows="1" autocomplete="off" maxlength="500" placeholder="Ask about risk, callers, or tests…"></textarea><div class="chat-form-bottom"><span class="chat-hint">Enter to send · Shift + Enter for a new line</span><button class="button button-primary chat-send" type="submit" aria-label="Send message"><span>Send</span><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M4 12 12 4M5 4h7v7"/></svg></button></div></form>';
  document.body.append(fab, box);
  const log = $(".chat-log"), input = $("#chat-in"), form = $(".chat-form"), chips = $(".chat-chips"), send = $(".chat-send");
  const history = [];
  const say = (who, text) => { const m = document.createElement("div"); m.className = "msg " + who; m.textContent = text; log.append(m); log.scrollTop = log.scrollHeight; return m; };
  let busy = false;
  const syncSend = () => { send.disabled = busy || !input.value.trim(); };
  const toggle = (open) => {
    box.classList.toggle("open", open); fab.setAttribute("aria-expanded", String(open));
    if (open) { if (!log.children.length) say("a", "Hi! I can explain what this PR touches, which change is riskiest, and which tests to run first."); input.focus(); } else fab.focus();
  };
  fab.addEventListener("click", () => toggle(!box.classList.contains("open")));
  $(".chat-x").addEventListener("click", () => toggle(false));
  box.addEventListener("keydown", (e) => { if (e.key === "Escape") toggle(false); });
  ["Which change is riskiest?", "Which tests should I run first?", "Explain the longest call path"].forEach((q) => {
    const c = document.createElement("button"); c.type = "button"; c.className = "chat-suggestion"; c.textContent = q;
    c.addEventListener("click", () => ask(q)); chips.append(c);
  });
  const context = () => { try { const t = $(".raw-json pre"); return t ? JSON.parse(t.textContent) : null; } catch { return null; } };
  async function ask(q) {
    q = q.trim();
    if (!q || busy) return;
    busy = true; chips.hidden = true; input.value = ""; syncSend(); log.setAttribute("aria-busy", "true");
    say("u", q); history.push({ role: "user", content: q });
    const wait = say("a", "Thinking…"); wait.classList.add("wait");
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 70000);
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, signal: ctl.signal, body: JSON.stringify({ pr, messages: history.slice(-8), analysis: context() }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        const detail = d && typeof d.detail === "string" ? d.detail :
          Array.isArray(d?.detail) ? "Chat couldn't use this analysis. Reload the page and try again." : "";
        throw new Error([404, 405, 501, 503].includes(r.status) ?
          "Chat isn't enabled on this deployment yet." : detail || "Something went wrong. Try again.");
      }
      wait.textContent = d.reply || "I couldn't produce an answer."; wait.classList.remove("wait"); history.push({ role: "assistant", content: wait.textContent });
    } catch (e) {
      wait.textContent = e.name === "AbortError" ? "That took too long. Try a shorter question." : e.message; wait.classList.remove("wait"); wait.classList.add("err"); history.pop();
    } finally { clearTimeout(timer); busy = false; log.removeAttribute("aria-busy"); syncSend(); log.scrollTop = log.scrollHeight; input.focus(); }
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); ask(input.value); });
  input.addEventListener("input", syncSend);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  syncSend();
})();
