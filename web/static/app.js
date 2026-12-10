"use strict";
// Nightdesk page. No build step. Data goes into the DOM with textContent only.

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text; return e; };
const DASH = "–";   // "no reading" is a real state

// Tabs, in order. `phase` marks a screen that is not built yet: it is shown, but inactive.
const TABS = [
  { id: "sprint", label: "Sprint", phase: 2 },
  { id: "chief", label: "Chief", phase: 5 },
  { id: "sessions", label: "Sessions", search: "search sessions", deep: true },
  { id: "projects", label: "Projects", phase: 3 },
  { id: "heatmap", label: "Heatmap", phase: 3 },
  { id: "admin", label: "Admin", phase: 3 },
];
const ICONS = {
  refresh: "M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6",
  plus: "M12 5v14M5 12h14",
  folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  broadcast: "M4 10v4h3l8 4V6l-8 4zM18 9.5a4 4 0 0 1 0 5",
  mail: "M4 6h16v12H4zM4 7l8 6 8-6",
  chat: "M5 5h14v10H10l-4 4v-4H5zM9 9h6M9 12h4",
};
const ROUNDS = [
  { id: "refresh", label: "Refresh" },
  { id: "plus", label: "New session", phase: 2, cls: "plus" },
  { id: "folder", label: "Open project folder", phase: 2 },
  { id: "broadcast", label: "Broadcast to every live session", phase: 4 },
  { id: "mail", label: "Agent mail", phase: 4 },
  { id: "chat", label: "Quick chat", phase: 7 },
];
const SWITCHES = [{ label: "Night", phase: 6 }, { label: "AFK", phase: 6 }];
const COLUMNS = [   // the Sessions table; `sort` is the key the server accepts
  { id: "agent", label: "Agent" }, { id: "name", label: "Name", sort: "name", left: true },
  { id: "status", label: "Status", sort: "status" }, { id: "resume", label: "Resume" },
  { id: "project", label: "Project", sort: "project" }, { id: "model", label: "Model", sort: "model" },
  { id: "turns", label: "Turns", sort: "turns" }, { id: "context", label: "Context", sort: "context" },
  { id: "created", label: "Created", sort: "created" }, { id: "modified", label: "Modified", sort: "modified" },
];
const state = { tab: "sessions", q: "", deep: false, live: false, noise: false, sort: "", desc: true,
  digest: null, open: null, lastNote: "", shell: null };
const BUSY = new Set(["working", "waiting"]);   // the states that earn a tint and a glow
const notYet = (phase) => "Not built yet. Arrives with phase " + phase + ".";

async function api(path, opts) {
  const r = await fetch(path, Object.assign({ credentials: "same-origin" }, opts));
  if (r.status === 401 && path !== "/api/login") { showLogin(); throw new Error("signed out"); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || ("Request failed (" + r.status + ")"));
  return body;
}

// ---- formatting ----------------------------------------------------------
function ago(iso) {
  if (!iso) return DASH;
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (!isFinite(s)) return DASH;
  if (s < 90) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}
function stamp(iso) {   // 12/1 6:26a
  if (!iso) return DASH;
  const d = new Date(iso); if (isNaN(d)) return DASH;
  const h = d.getHours(), m = String(d.getMinutes()).padStart(2, "0");
  return (d.getMonth() + 1) + "/" + d.getDate() + " " + (h % 12 || 12) + ":" + m + (h < 12 ? "a" : "p");
}
function until(epoch) {
  const s = epoch - Date.now() / 1000; if (!(s > 0)) return "now";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? d + "d " + h + "h" : h ? h + "h " + m + "m" : m + "m";
}
const tokens = (n) => n === null || n === undefined ? null : n >= 1000 ? Math.round(n / 1000) + "k" : String(n);
const shortModel = (m) => m ? m.replace(/^claude-/, "") : DASH;
const titleOf = (s) => s.name || s.summary || (s.first_message || "").split("\n")[0] || "(nothing typed yet)";
// Ledger words become display words here, at the last moment, and nowhere else.
function pillFor(s) {
  if (s.status === "live") return s.activity || "live";
  if (s.status === "starting") return "starting";
  return "ended";
}
function endedWhy(s) {
  if (s.status === "lost") return "The process disappeared without saying goodbye (crash, kill or reboot).";
  if (s.status === "killed") return "Ended from Nightdesk.";
  if (s.status === "ended") return s.end_reason ? "Ended: " + s.end_reason : "Ended.";
  return "";
}

// ---- small components ----------------------------------------------------
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 24 24");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", ICONS[name]); svg.appendChild(p);
  svg.setAttribute("aria-hidden", "true"); return svg;
}
function bar(pct, cls) {
  const b = el("span", "bar " + (cls || "")); const i = el("i");
  i.style.width = Math.max(0, Math.min(100, pct)) + "%"; b.appendChild(i); return b;
}
function pill(s) {
  const word = pillFor(s); const p = el("span", "pill " + (word === "starting" ? "live" : word), word);
  p.dataset.sid = s.session_id; return p;
}
function ctx(s) {   // a bar when the agent reported a percentage; a token count when it did not; a dash when neither
  const c = el("span", "ctx"); c.dataset.ctx = s.session_id; fillCtx(c, s); return c;
}
function fillCtx(c, s) {
  const key = s.context_pct !== null && s.context_pct !== undefined ? "p" + Math.round(s.context_pct) : "t" + s.context_tokens;
  if (c.dataset.key === key) return; c.dataset.key = key; c.textContent = "";
  if (key[0] === "p") { c.appendChild(bar(s.context_pct)); c.appendChild(el("b", "", Math.round(s.context_pct) + "%")); }
  else { const t = tokens(s.context_tokens); c.appendChild(el("span", "", t === null ? DASH : t + " tok")); }
}
function hoverCard(target, textFn) {
  const show = (x, y) => { const h = $("hover"); h.textContent = textFn(); h.hidden = false;
    const r = h.getBoundingClientRect();
    h.style.left = Math.max(8, Math.min(x - r.width / 2, innerWidth - r.width - 8)) + "px"; h.style.top = (y + 14) + "px"; };
  const hide = () => { $("hover").hidden = true; };
  target.addEventListener("mousemove", (e) => show(e.clientX, e.clientY));
  target.addEventListener("mouseleave", hide);
  target.addEventListener("focus", () => { const r = target.getBoundingClientRect(); show(r.left + r.width / 2, r.bottom - 8); });
  target.addEventListener("blur", hide);
}

// ---- the frame -----------------------------------------------------------
function drawBrand() {
  const t = window.NIGHTDESK_THEME || { wordmark: ["Night", "Desk"], tagline: "" };
  $("w1").textContent = t.wordmark[0];
  $("w2").textContent = ""; [...t.wordmark[1]].forEach((ch) => $("w2").appendChild(el("span", "", ch)));
  $("tagline").textContent = t.tagline; document.title = t.wordmark.join("");
}
function drawFrame() {
  const tabs = $("tabs"); tabs.textContent = "";
  TABS.forEach((t) => {
    const b = el("button", "tab" + (t.phase ? " off" : ""), t.label); b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(t.id === state.tab));
    if (t.phase) { b.setAttribute("aria-disabled", "true"); b.title = notYet(t.phase); }
    else b.addEventListener("click", () => { state.tab = t.id; drawFrame(); load(); });
    tabs.appendChild(b);
  });
  const tab = TABS.find((t) => t.id === state.tab);
  $("q").placeholder = tab.search || "nothing to search here"; $("q").disabled = !tab.search;
  $("deep").hidden = !tab.deep;

  const rounds = $("rounds"); rounds.textContent = "";
  ROUNDS.forEach((r) => {
    const b = el("button", "round " + (r.cls || "") + (r.phase ? " off" : "")); b.appendChild(icon(r.id));
    b.setAttribute("aria-label", r.label); b.title = r.phase ? r.label + ". " + notYet(r.phase) : r.label;
    if (r.phase) b.setAttribute("aria-disabled", "true");
    else if (r.id === "refresh") b.addEventListener("click", async () => { await load(); await poll(); });
    rounds.appendChild(b);
  });
  const sw = $("switches"); sw.textContent = "";
  SWITCHES.forEach((s) => { const b = el("button", "switch off", s.label); b.appendChild(el("span", "state", DASH));
    b.setAttribute("aria-disabled", "true"); b.title = notYet(s.phase); sw.appendChild(b); });
}
function drawUsage(agents) {
  const u = $("usage"); u.textContent = "";
  const lg = el("div", "legend"); const a = el("div", "u"); a.appendChild(el("i")); a.appendChild(document.createTextNode("Used"));
  const b = el("div", "t"); b.appendChild(el("i")); b.appendChild(document.createTextNode("Time")); lg.appendChild(a); lg.appendChild(b); u.appendChild(lg);
  agents.forEach((ag) => {
    const cell = el("div", "ucell"); cell.appendChild(el("span", "who", ag.short));
    const wins = el("div", "wins");
    if (!ag.usage.windows.length) wins.appendChild(el("div", "unote", "no reading yet"));
    ag.usage.windows.forEach((w) => {
      const row = el("div", "uwin"); row.appendChild(el("span", "wl", w.label));
      if (w.state === "not_started") row.appendChild(el("span", "unote", "not started"));
      else {
        const bars = el("div", "bars");
        if (w.used_pct !== null) bars.appendChild(bar(w.used_pct, "u"));
        if (w.elapsed_pct !== null) bars.appendChild(bar(w.elapsed_pct, "t"));
        if (w.used_pct !== null && w.elapsed_pct !== null && w.used_pct > w.elapsed_pct) row.classList.add("ahead");
        row.appendChild(bars);
      }
      wins.appendChild(row);
    });
    cell.appendChild(wins); u.appendChild(cell);
  });
}
function usageText() {
  const agents = (state.shell && state.shell.agents) || []; const out = [];
  agents.forEach((ag) => {
    out.push(ag.display);
    if (!ag.usage.windows.length) out.push("  No usage reading yet. One arrives after a session's next reply.");
    ag.usage.windows.forEach((w) => {
      if (w.state === "not_started") return out.push("  " + w.label + ": window not started");
      const used = w.used_pct === null ? "unknown" : Math.round(w.used_pct) + "% used";
      const time = w.elapsed_pct === null ? "" : ", " + Math.round(w.elapsed_pct) + "% of the window gone";
      const pace = w.used_pct !== null && w.elapsed_pct !== null && w.used_pct > w.elapsed_pct ? "  (ahead of pace)" : "";
      out.push("  " + w.label + ": " + used + time + pace + (w.resets_at ? "\n      resets in " + until(w.resets_at) : ""));
    });
    if (ag.usage.age_seconds !== null) out.push("  as reported " + ago(new Date(ag.usage.read_at * 1000).toISOString()));
  });
  return out.join("\n");
}
function drawOffice(desks) {
  const d = $("desks"); const key = JSON.stringify(desks.map((x) => [x.name, x.lit, x.problem]));
  if (d.dataset.key === key) return; d.dataset.key = key; d.textContent = "";
  if (!desks.length) d.appendChild(el("span", "unote", "no desks yet"));
  desks.forEach((x) => {
    const c = el("span", "desk" + (x.lit ? " lit" : "") + (x.problem ? " problem" : ""), x.name);
    c.title = x.problem ? "Could not be started: " + x.problem : x.lit ? "At its desk" : "Not running";
    d.appendChild(c);
  });
}

// ---- Sessions ------------------------------------------------------------
function resumeCell(s) {
  const td = el("div", "td resume");
  if (s.status === "live" || s.status === "starting") return td;   // never offer a second copy of a running session
  const b = el("button", "btn primary", "Copy cmd"); b.title = "Copy the command that resumes this conversation. One-click resume arrives with phase 2.";
  b.addEventListener("click", async (e) => { e.stopPropagation();
    const cmd = "claude --resume " + s.agent_session_id;
    try { await navigator.clipboard.writeText(cmd); b.textContent = "Copied"; } catch (_) { b.textContent = "See row"; }
    setTimeout(() => { b.textContent = "Copy cmd"; }, 1600); });
  td.appendChild(b); return td;
}
function rowFor(s, hit) {
  const word = pillFor(s);
  const r = el("div", "tr" + (BUSY.has(word) ? " busy" : ""));
  r.dataset.sid = s.session_id; r.tabIndex = 0;
  const a = el("div", "td agent"); a.appendChild(el("span", "tag", "#" + s.agent)); r.appendChild(a);
  const n = el("div", "td name", titleOf(s)); n.title = titleOf(s);
  if (s.standing) { const c = el("span", "chip", "desk"); c.title = "A standing session: brought back after a reboot"; n.appendChild(c); }
  if (hit) { const h = el("span", "hit"); markInto(h, hit); n.appendChild(h); n.style.whiteSpace = "normal"; }
  r.appendChild(n);
  const st = el("div", "td status"); const p = pill(s); const why = endedWhy(s); if (why) p.title = why; st.appendChild(p); r.appendChild(st);
  r.appendChild(resumeCell(s));
  r.appendChild(el("div", "td project", s.project || DASH));
  r.appendChild(el("div", "td model", shortModel(s.model)));
  r.appendChild(el("div", "td turns", s.turns === null ? DASH : String(s.turns)));
  const c = el("div", "td context"); c.appendChild(ctx(s)); r.appendChild(c);
  r.appendChild(el("div", "td created", stamp(s.started_at)));
  r.appendChild(el("div", "td modified", stamp(s.last_seen)));
  r.appendChild(el("div", "sub", [s.project, shortModel(s.model), ago(s.last_seen)].filter((x) => x && x !== DASH).join(" · ")));
  const toggle = () => toggleDetail(s.session_id, r);
  r.addEventListener("click", toggle);
  r.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); toggle(); } });
  return r;
}
function markInto(node, snippet) {   // the server marks matches with \u0002 … \u0003
  snippet.split(/(\u0002[^\u0003]*\u0003)/).forEach((part) => {
    if (part.startsWith("\u0002")) node.appendChild(el("mark", "", part.slice(1, -1)));
    else node.appendChild(document.createTextNode(part));
  });
}
function thead() {
  const h = el("div", "tr thead");
  COLUMNS.forEach((c) => {
    const sortable = c.sort && !(state.deep && state.q);
    const th = el(sortable ? "button" : "div", "th" + (c.left ? " left" : ""), c.label);
    if (sortable) {
      if (state.sort === c.sort) th.setAttribute("aria-sort", state.desc ? "descending" : "ascending");
      th.addEventListener("click", () => { if (state.sort === c.sort) state.desc = !state.desc; else { state.sort = c.sort; state.desc = true; } load(); });
    }
    h.appendChild(th);
  });
  return h;
}
async function toggleDetail(sid, row) {
  const next = row.nextElementSibling;
  if (next && next.classList.contains("detail")) { next.remove(); state.open = null; return; }
  document.querySelectorAll(".detail").forEach((d) => d.remove());
  state.open = sid;
  const box = el("div", "detail"); box.appendChild(el("div", "label", "Loading")); row.after(box);
  try {
    const s = await api("/api/sessions/" + encodeURIComponent(sid) + "?turns=8");
    box.textContent = "";
    const dl = el("dl");
    const add = (k, v, mono) => { dl.appendChild(el("dt", "label", k)); dl.appendChild(el("dd", mono ? "mono" : "", v)); };
    add("Status", s.status === "live" ? "Live, " + (s.activity || "activity unknown") : endedWhy(s) || s.status);
    if (s.summary && s.summary !== titleOf(s)) add("About", s.summary);
    add("Folder", s.cwd || "unknown", true);
    add("Context", s.context_pct !== null ? Math.round(s.context_pct) + "% of the window, as Claude Code reported it"
      : s.context_tokens !== null ? s.context_tokens.toLocaleString() + " tokens (window size not reported for this session)" : "unknown");
    add("First prompt", s.first_message || "unknown");
    if (s.resume_hint && s.status !== "live") add("Resume", s.resume_hint, true);
    box.appendChild(dl);
    if (s.recent_turns.length) box.appendChild(el("div", "label", "Latest"));
    s.recent_turns.forEach((t) => {
      const d = el("div", "turn " + t.role);
      d.appendChild(el("span", "label", (t.role === "user" ? "You" : "The session") + " " + ago(t.ts)));
      d.appendChild(document.createTextNode(t.text.length > 900 ? t.text.slice(0, 900) + " …" : t.text));
      box.appendChild(d);
    });
  } catch (e) { box.textContent = e.message; }
}
function toggleBtn(label, key, title) {
  const b = el("button", "", label); b.setAttribute("aria-pressed", String(state[key])); if (title) b.title = title;
  b.addEventListener("click", () => { state[key] = !state[key]; load(); }); return b;
}
async function loadSessions() {
  const main = $("content");
  let rows, total, noteText = "";
  if (state.deep && state.q.trim()) {
    const r = await api("/api/search?q=" + encodeURIComponent(state.q));
    rows = r.hits.map((h) => rowFor(h, h.snippet)); total = rows.length;
    noteText = rows.length ? "matches inside conversations, newest first" : "Nothing in any conversation matches that.";
  } else {
    const p = new URLSearchParams({ q: state.q, scope: state.live ? "live" : "all", noise: state.noise ? "1" : "0",
      limit: "300", sort: state.sort, dir: state.desc ? "desc" : "asc" });
    const r = await api("/api/sessions?" + p);
    rows = r.sessions.map((s) => rowFor(s)); total = r.total;
    noteText = r.total === 0 ? (state.q ? "No session matches that." : "No sessions recorded yet.")
      : r.total > rows.length ? "showing the first " + rows.length : "";
  }
  main.textContent = "";
  const head = el("div", "heading"); const l = el("span", "label", "Sessions"); l.appendChild(el("span", "n", String(total))); head.appendChild(l);
  const sorts = el("div", "sorts");
  sorts.appendChild(toggleBtn("Live only", "live"));
  sorts.appendChild(toggleBtn("Show noise", "noise", "Headless runs and sessions where nothing happened"));
  head.appendChild(sorts); head.appendChild(el("span", "note", noteText)); main.appendChild(head);
  const table = el("div", "table"); table.appendChild(thead()); rows.forEach((r) => table.appendChild(r));
  if (!rows.length) table.appendChild(el("div", "empty", noteText));
  main.appendChild(table); state.open = null;
}
async function load() {
  $("deep").setAttribute("aria-pressed", String(state.deep));
  try { if (state.tab === "sessions") await loadSessions(); }
  catch (e) { if (e.message !== "signed out") { $("content").textContent = ""; $("content").appendChild(el("div", "empty", e.message)); } }
}
// The poll repaints the frame and the status pills in place. It never rebuilds the table under an open row.
async function poll() {
  if ($("app").hidden || document.hidden) return;
  try {
    const r = await api("/api/shell"); state.shell = r;
    const ukey = JSON.stringify(r.agents.map((a) => a.usage.windows));
    if ($("usage").dataset.key !== ukey) { $("usage").dataset.key = ukey; drawUsage(r.agents); }
    drawOffice(r.office);
    const byId = new Map(r.live.map((s) => [s.session_id, s]));
    document.querySelectorAll(".pill[data-sid]").forEach((p) => {
      const s = byId.get(p.dataset.sid); const word = s ? pillFor(s) : "ended";
      if (p.textContent !== word) { p.textContent = word; p.className = "pill " + (word === "starting" ? "live" : word);
        const row = p.closest(".tr"); if (row) row.classList.toggle("busy", BUSY.has(word)); }
    });
    document.querySelectorAll("[data-ctx]").forEach((c) => { const s = byId.get(c.dataset.ctx); if (s) fillCtx(c, s); });
    if (state.digest !== null && r.digest !== state.digest && state.open === null && !(state.deep && state.q)) await load();
    state.digest = r.digest;
  } catch (e) { /* the next poll says so if it is still down */ }
}

// ---- sign in -------------------------------------------------------------
function showLogin(msg) { $("app").hidden = true; $("login").hidden = false; $("login-err").textContent = msg || ""; $("pass").focus(); }
async function showApp() { $("login").hidden = true; $("app").hidden = false; drawFrame(); await load(); await poll(); }
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault(); $("login-err").textContent = "";
  try {
    await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passphrase: $("pass").value }) });
    $("pass").value = ""; await showApp();
  } catch (err) { $("login-err").textContent = err.message; }
});
$("signout").addEventListener("click", async () => { try { await api("/api/logout", { method: "POST" }); } catch (_) {} showLogin(); });

let typing = null;
$("q").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { state.q = $("q").value; load(); }, 220); });
$("deep").addEventListener("click", () => { state.deep = !state.deep; load(); });
hoverCard($("usage"), usageText);

drawBrand();
(async function start() {
  try {
    const s = await api("/api/state");
    if (!s.configured) return showLogin("No passphrase is set yet. Run `nd passwd` on the host, then reload.");
    if (s.authed) await showApp(); else showLogin();
  } catch (e) { showLogin(e.message); }
  setInterval(poll, 5000);
})();
