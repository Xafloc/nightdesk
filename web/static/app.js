"use strict";
// Nightdesk page. No build step. Data goes into the DOM with textContent only.

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text; return e; };
const DASH = "–";   // "no reading" is a real state

// Tabs, in order. `phase` marks a screen that is not built yet: it is shown, but inactive.
const TABS = [
  { id: "sprint", label: "Sprint", search: "search the board" },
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
  { id: "plus", label: "New session", cls: "plus" },
  { id: "folder", label: "Projects", phase: 3 },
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
const state = { tab: "sprint", q: "", deep: false, live: false, noise: false, sort: "", desc: true,
  digest: null, needsMe: true, shell: null };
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
    else b.addEventListener("click", () => { state.tab = t.id; state.q = ""; $("q").value = ""; drawFrame(); load(); });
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
    else if (r.id === "plus") b.addEventListener("click", () => newSession());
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
    const c = el("button", "desk" + (x.lit ? " lit" : "") + (x.problem ? " problem" : ""), x.name);
    c.title = x.problem ? "Could not be started: " + x.problem : x.lit ? "At its desk. Click to open." : "Away. Click to call it back to its desk.";
    c.addEventListener("click", async () => { if (!x.session_id) return;
      if (x.lit) return interact(x.session_id);
      if (await confirmBox("Call " + x.name + " back to its desk? Its conversation is resumed where it stopped.", "Resume")) await resumeSession(x.session_id); });
    d.appendChild(c);
  });
}

// ---- Sessions ------------------------------------------------------------
function resumeCell(s) {
  const td = el("div", "td resume");
  if (s.status === "live" || s.status === "starting") return td;   // never offer a second copy of a running session
  const b = el("button", "btn primary", "Resume");
  b.addEventListener("click", async (e) => { e.stopPropagation();
    if (await confirmBox("Resume “" + titleOf(s) + "” in " + (s.project || "its folder") + "?", "Resume")) await resumeSession(s.session_id); });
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
  const toggle = () => interact(s.session_id);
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
  main.appendChild(table);
}
async function load() {
  $("deep").setAttribute("aria-pressed", String(state.deep));
  try { if (state.tab === "sessions") await loadSessions(); else if (state.tab === "sprint") await loadSprint(); }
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
        const row = p.closest(".tr, .scard"); if (row) row.classList.toggle("busy", BUSY.has(word)); }
    });
    document.querySelectorAll("[data-ctx]").forEach((c) => { const s = byId.get(c.dataset.ctx); if (s) fillCtx(c, s); });
    if (state.digest !== null && r.digest !== state.digest && !modalOpen() && !(state.deep && state.q)) await load();
    state.digest = r.digest;
  } catch (e) { /* the next poll says so if it is still down */ }
}

// ---- dialogs -------------------------------------------------------------
const modalOpen = () => !!document.querySelector(".veil");
function toast(text, bad) {
  const t = el("div", "toast" + (bad ? " bad" : ""), text); $("toasts").appendChild(t);
  setTimeout(() => t.remove(), bad ? 9000 : 3500);
}
function modal(title, cls) {
  const veil = el("div", "veil"); const box = el("div", "modal " + (cls || "")); box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
  const head = el("div", "mhead"); head.appendChild(el("div", "section-name", title)); box.appendChild(head);
  const body = el("div", "mbody"); box.appendChild(body); const foot = el("div", "mfoot"); box.appendChild(foot);
  veil.appendChild(box); document.body.appendChild(veil);
  const m = { veil, box, head, body, foot, onclose: null, close() { if (!veil.isConnected) return; veil.remove(); document.removeEventListener("keydown", esc); if (m.onclose) m.onclose(); } };
  const esc = (e) => { if (e.key === "Escape" && document.querySelector(".veil:last-of-type") === veil) m.close(); };
  document.addEventListener("keydown", esc);
  veil.addEventListener("mousedown", (e) => { if (e.target === veil) m.close(); });
  return m;
}
function btn(label, cls, fn) { const b = el("button", "btn " + (cls || ""), label); if (fn) b.addEventListener("click", fn); return b; }
// Every caller must await this. A forgotten await is truthy and would run the destructive branch unasked.
function confirmBox(text, yesLabel, danger) {
  return new Promise((resolve) => {
    const m = modal("Confirm", "small"); m.body.appendChild(el("p", "ctext", text));
    let answered = false; m.onclose = () => { if (!answered) resolve(false); };
    m.foot.appendChild(btn("Cancel", "", () => m.close()));
    const yes = btn(yesLabel || "Yes", danger ? "danger" : "primary", () => { answered = true; m.close(); resolve(true); });
    m.foot.appendChild(yes); m.foot.firstChild.focus();
  });
}
async function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
}
async function act(fn, done) {   // run an action; a refusal is shown as the sentence the server gave
  try { const r = await fn(); if (done) toast(done); await load(); await poll(); return r; }
  catch (e) { if (e.message !== "signed out") toast(e.message, true); return null; }
}
const resumeSession = (sid) => act(() => post("/api/sessions/" + sid + "/resume"), "Resuming. It appears as live in a few seconds.");
async function endSession(s) {
  const word = s.standing ? "Send “" + titleOf(s) + "” on a break? The process is ended and the conversation is kept."
    : "End “" + titleOf(s) + "”? The process is ended. The conversation is kept and can be resumed.";
  if (!(await confirmBox(word, s.standing ? "Break time" : "End", true))) return false;
  return !!(await act(() => post("/api/sessions/" + s.session_id + "/end"), "Ended."));
}

// ---- the message box: text, attachments, voice ---------------------------
// Attachments are uploaded to the host and named by the hash of their bytes. The session is
// given the path and reads the file itself.
function composer(placeholder) {
  const wrap = el("div", "composer"); const box = el("textarea", "msg"); box.placeholder = placeholder; wrap.appendChild(box);
  const files = el("div", "afiles"); wrap.appendChild(files); const bar = el("div", "cbar"); wrap.appendChild(bar);
  const attached = [];
  function draw() { files.textContent = "";
    attached.forEach((a, i) => { const c = el("span", "afile"); if (a.thumb) { const im = el("img"); im.src = a.thumb; im.alt = ""; c.appendChild(im); }
      c.appendChild(el("span", "", a.name + (a.path ? "" : " …"))); const x = el("button", "ax", "×"); x.title = "Remove";
      x.addEventListener("click", () => { attached.splice(i, 1); draw(); }); c.appendChild(x); files.appendChild(c); }); }
  async function add(file) {
    if (!file) return;
    const item = { name: file.name || "screenshot.png", path: null, image: (file.type || "").startsWith("image/"), thumb: null };
    if (item.image) item.thumb = URL.createObjectURL(file);
    attached.push(item); draw();
    try {
      const r = await fetch("/api/uploads", { method: "POST", credentials: "same-origin", body: file,
        headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(item.name) } });
      const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || "The upload failed.");
      item.path = j.path; item.image = j.image; draw();
    } catch (e) { attached.splice(attached.indexOf(item), 1); draw(); toast(item.name + ": " + e.message, true); }
  }
  box.addEventListener("paste", (e) => { const fs = [...(e.clipboardData ? e.clipboardData.files : [])];
    if (fs.length) { e.preventDefault(); fs.forEach(add); } });
  wrap.addEventListener("dragover", (e) => { e.preventDefault(); wrap.classList.add("drop"); });
  wrap.addEventListener("dragleave", () => wrap.classList.remove("drop"));
  wrap.addEventListener("drop", (e) => { e.preventDefault(); wrap.classList.remove("drop"); [...e.dataTransfer.files].forEach(add); });
  const input = el("input"); input.type = "file"; input.multiple = true; input.hidden = true; wrap.appendChild(input);
  input.addEventListener("change", () => { [...input.files].forEach(add); input.value = ""; });
  const ab = btn("Image or file", "tiny", () => input.click()); ab.title = "Attach a screenshot, photo or file. You can also paste or drop one into the box."; bar.appendChild(ab);

  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (SR) {   // shown only where the browser can do it
    const mic = btn("Speak", "tiny"); mic.title = "Dictate into the box. Your browser turns the speech into text, using its maker's speech service."; let rec = null, base = "";
    const stop = () => { if (rec) { try { rec.stop(); } catch (_) {} rec = null; } mic.textContent = "Speak"; mic.classList.remove("rec"); };
    mic.addEventListener("click", () => {
      if (rec) return stop();
      rec = new SR(); rec.continuous = true; rec.interimResults = true; rec.lang = navigator.language || "en-US"; base = box.value ? box.value.replace(/\s*$/, " ") : "";
      rec.onresult = (e) => { let t = ""; for (let i = 0; i < e.results.length; i++) t += e.results[i][0].transcript; box.value = base + t; };
      rec.onerror = (e) => { if (e.error !== "no-speech" && e.error !== "aborted") toast(e.error === "not-allowed" ? "The browser was not allowed to use the microphone." : "Dictation stopped: " + e.error, true); stop(); };
      rec.onend = stop;
      try { rec.start(); mic.textContent = "Listening · stop"; mic.classList.add("rec"); } catch (_) { stop(); }
    });
    bar.appendChild(mic); wrap.stopVoice = stop;
  }
  return { wrap, box,
    busy: () => attached.some((a) => !a.path),
    text() { const t = box.value.trim(); const lines = attached.filter((a) => a.path).map((a) => (a.image ? "Attached image: " : "Attached file: ") + a.path);
      return lines.length ? (t ? t + "\n\n" : "") + lines.join("\n") : t; },
    clear() { box.value = ""; attached.length = 0; draw(); if (wrap.stopVoice) wrap.stopVoice(); } };
}

async function adoptSession(s) {
  if (!(await confirmBox("Move “" + titleOf(s) + "” into Nightdesk? Its current process is ended and the same conversation is resumed here, in tmux. "
    + "It must be idle. If you are typing in that terminal now, this closes it.", "Move it", true))) return false;
  return !!(await act(() => post("/api/sessions/" + s.session_id + "/adopt"), "Moved. It is resuming here and appears as live in a few seconds."));
}

// ---- Sprint --------------------------------------------------------------
function chipRow(items) { const r = el("div", "crow"); items.forEach((i) => i && r.appendChild(i)); return r; }
function sessionCard(s) {
  const word = pillFor(s); const live = word !== "ended";
  const c = el("div", "scard" + (BUSY.has(word) ? " busy" : "")); c.dataset.search = (titleOf(s) + " " + (s.project || "")).toLowerCase();
  const top = el("div", "ctop"); top.appendChild(el("span", "tag", "#" + s.agent));
  if (s.standing) top.appendChild(el("span", "tag solid", "desk"));
  if (s.managed === false) { const o = el("span", "tag white", "outside"); o.title = "Running in a terminal outside Nightdesk. You can read it here; to reply, end it or open its terminal, move it in."; top.appendChild(o); }
  const p = pill(s); const why = endedWhy(s); if (why) p.title = why; p.classList.add("right"); top.appendChild(p); c.appendChild(top);
  c.appendChild(el("div", "ctitle", titleOf(s)));
  const cx = el("div", "cctx"); cx.appendChild(ctx(s)); c.appendChild(cx);
  c.appendChild(el("div", "cline", [s.project, shortModel(s.model), live ? (s.activity || "activity unknown") : "ended", ago(s.last_seen)].filter((x) => x && x !== DASH).join(" · ")));
  const open = btn("Open", live ? "primary" : "", () => interact(s.session_id));
  if (live && s.managed === false) c.appendChild(chipRow([open, btn("Move into Nightdesk", "", () => adoptSession(s))]));
  else if (live) c.appendChild(chipRow([open, btn("Terminal", "", () => terminal(s)), btn(s.standing ? "Break time" : "End", "danger", () => endSession(s))]));
  else c.appendChild(chipRow([btn("Resume", "primary", () => resumeSession(s.session_id)), open,
    btn("Done", "", () => act(() => post("/api/sessions/" + s.session_id + "/archive"), "Filed. It stays in Sessions under Show noise."))]));
  return c;
}
function planCard(p) {
  const c = el("div", "scard"); c.dataset.search = (p.name + " " + p.project).toLowerCase();
  const top = el("div", "ctop"); top.appendChild(el("span", "tag", "#claude")); top.appendChild(el("span", "tag white", "planned"));
  top.appendChild(el("span", "cmeta right", p.words + (p.words === 1 ? " word" : " words"))); c.appendChild(top);
  c.appendChild(el("div", "ctitle", p.name));
  c.appendChild(el("div", "cline", ["opens in " + p.project, p.model ? shortModel(p.model) : null, p.effort].filter(Boolean).join(" · ")));
  c.appendChild(chipRow([
    btn("Start", "primary", () => act(() => post("/api/plans/" + p.id), "Starting. It appears as live in a few seconds.")),
    btn("Cancel", "", async () => { if (await confirmBox("Remove the card “" + p.name + "” from the plan?", "Remove", true))
      await act(() => api("/api/plans/" + p.id, { method: "DELETE", headers: { "Content-Type": "application/json" } })); }),
    btn("Prompt", "", () => { const m = modal("Prompt", "small"); m.body.appendChild(el("pre", "ptext", p.prompt || "(no prompt: the session opens and waits)")); m.foot.appendChild(btn("Close", "", () => m.close())); }),
  ]));
  return c;
}
async function loadSprint() {
  const [plans, all] = await Promise.all([api("/api/plans"), api("/api/sessions?limit=80")]);
  const live = all.sessions.filter((s) => s.status === "live" || s.status === "starting");
  const ended = all.sessions.filter((s) => s.status !== "live" && s.status !== "starting").slice(0, 20);
  const order = (a, b) => (BUSY.has(pillFor(b)) - BUSY.has(pillFor(a)));
  if (state.needsMe) live.sort(order);
  const main = $("content"); main.textContent = ""; const cols = el("div", "sprint");
  const col = (label, n, extra, cards, empty) => { const c = el("div", "scol"); const h = el("div", "heading");
    const l = el("span", "label", label); l.appendChild(el("span", "n", String(n))); h.appendChild(l); if (extra) h.appendChild(extra); c.appendChild(h);
    cards.forEach((x) => c.appendChild(x)); if (!cards.length) c.appendChild(el("div", "empty", empty)); return c; };
  const sorts = el("div", "sorts"); sorts.appendChild(toggleBtn("Needs me first", "needsMe", "Working and waiting sessions at the top"));
  cols.appendChild(col("Sprint plan", plans.plans.length + ended.length, null,
    plans.plans.map(planCard).concat(ended.map(sessionCard)), "Nothing planned. The plus button files a card here or launches a session."));
  cols.appendChild(col("In process", live.length, sorts, live.map(sessionCard), "No session is running."));
  main.appendChild(cols); filterCards();
}
function filterCards() {
  const q = state.q.trim().toLowerCase();
  document.querySelectorAll(".scard").forEach((c) => { c.hidden = !!q && !c.dataset.search.includes(q); });
}

// ---- Interact: read one session's conversation and reply -----------------
async function interact(sid) {
  const m = modal("Interact", "wide"); let timer = null, lastKey = "", limit = 30, sess = null;
  const sub = el("div", "isub"); m.head.appendChild(sub);
  const convo = el("div", "convo"); m.body.appendChild(convo);
  const activity = el("div", "activity"); m.body.appendChild(activity);
  const pend = el("div", "pending"); m.body.appendChild(pend);
  m.body.appendChild(el("div", "label", "Your message"));
  const comp = composer("what you want to say to this session — Enter sends, Shift+Enter starts a new line. Paste a screenshot here."); const box = comp.box; m.body.appendChild(comp.wrap);
  const left = el("div", "fleft"); m.foot.appendChild(left);
  const send = btn("Send", "primary"); m.foot.appendChild(btn("Close", "", () => m.close())); m.foot.appendChild(send);
  m.onclose = () => { clearInterval(timer); comp.clear(); };

  async function refresh(force) {
    let d; try { d = await api("/api/sessions/" + sid + "/turns?limit=" + limit); } catch (e) { convo.textContent = e.message; return; }
    sess = d.session; const live = sess.status === "live";
    const key = JSON.stringify([d.turns.length && d.turns[d.turns.length - 1].id, d.turns.length, sess.status, sess.activity, sess.context_pct, d.pending.map((p) => [p.id, p.note])]);
    if (key === lastKey && !force) return; lastKey = key;
    sub.textContent = ""; sub.appendChild(el("span", "tag", "#" + sess.agent)); sub.appendChild(el("span", "ititle", titleOf(sess)));
    const r = el("span", "iright"); r.appendChild(ctx(sess)); r.appendChild(pill(sess));
    if (d.earlier) r.appendChild(btn("Show earlier", "tiny", () => { limit += 40; refresh(true); })); sub.appendChild(r);
    const atBottom = convo.scrollHeight - convo.scrollTop - convo.clientHeight < 60;
    convo.textContent = "";
    if (!d.turns.length) convo.appendChild(el("div", "empty", "Nothing has been said in this session yet."));
    d.turns.forEach((t) => { const div = el("div", "turn " + t.role);
      div.appendChild(el("span", "label", (t.role === "user" ? "You" : "The session") + " " + ago(t.ts)));
      div.appendChild(document.createTextNode(t.text)); convo.appendChild(div); });
    if (atBottom || force) convo.scrollTop = convo.scrollHeight;
    activity.textContent = live ? "◆ " + (sess.activity === "working" ? "Working" : sess.activity === "waiting" ? "Waiting on a permission prompt: open the terminal to answer it"
      : sess.activity === "idle" ? "Idle, waiting for you" : "Activity unknown") + " · last seen " + ago(sess.last_seen) : "◇ " + (endedWhy(sess) || "Not running");
    pend.textContent = "";
    d.pending.forEach((p) => { const row = el("div", "prow"); row.appendChild(el("span", "", "Queued: “" + (p.text.length > 80 ? p.text.slice(0, 80) + "…" : p.text) + "”. " + (p.note || "")));
      row.appendChild(btn("Cancel", "tiny", async () => { await post("/api/messages/" + p.id + "/cancel"); refresh(true); })); pend.appendChild(row); });
    left.textContent = "";
    if (live && sess.managed === false) left.appendChild(btn("Move into Nightdesk", "", async () => { if (await adoptSession(sess)) refresh(true); }));
    else if (live) { left.appendChild(btn("Terminal", "", () => terminal(sess)));
      left.appendChild(btn(sess.standing ? "Break time" : "End", "danger", async () => { if (await endSession(sess)) refresh(true); })); }
    else left.appendChild(btn("Resume", "primary", async () => { await resumeSession(sid); refresh(true); }));
    box.disabled = send.disabled = false;
    send.textContent = live ? "Send" : "Queue";
    send.title = live ? "" : "The session is not running. The message is delivered when it is resumed.";
  }
  async function doSend() {
    if (comp.busy()) return toast("An attachment is still uploading.");
    const text = comp.text(); if (!text) return;   // never send an empty line
    send.disabled = true;
    try { const r = await post("/api/sessions/" + sid + "/reply", { text }); comp.clear();
      toast(r.state === "delivered" ? "Sent." : "Queued. " + (r.note || "")); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); }
    send.disabled = false; refresh(true);
  }
  send.addEventListener("click", doSend);
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); doSend(); } });
  await refresh(true); timer = setInterval(() => { if (!document.hidden) refresh(false); }, 3000);
  if (innerWidth > 820) box.focus();
}

// ---- the in-page terminal ------------------------------------------------
let xtermReady = null;
function loadXterm() {
  if (!xtermReady) xtermReady = new Promise((resolve, reject) => {
    const css = el("link"); css.rel = "stylesheet"; css.href = "/static/vendor/xterm/xterm.css"; document.head.appendChild(css);
    const add = (src, next) => { const sc = el("script"); sc.src = src; sc.onload = next; sc.onerror = () => reject(new Error("The terminal files did not load.")); document.head.appendChild(sc); };
    add("/static/vendor/xterm/xterm.js", () => add("/static/vendor/xterm/addon-fit.js", resolve));
  });
  return xtermReady;
}
async function terminal(s) {
  const m = modal("Terminal", "term"); m.head.appendChild(el("span", "ititle", titleOf(s)));
  const note = el("span", "cmeta", "This is the session's real terminal. Closing this window leaves it running."); m.foot.appendChild(note);
  m.foot.appendChild(btn("Close", "", () => m.close()));
  const holder = el("div", "termbox"); m.body.appendChild(holder);
  try { await loadXterm(); } catch (e) { holder.textContent = e.message; return; }
  const css = getComputedStyle(document.documentElement);
  const t = new Terminal({ fontFamily: css.getPropertyValue("--mono"), fontSize: innerWidth < 820 ? 11 : 13, cursorBlink: true, scrollback: 5000,
    theme: { background: "#000000", foreground: css.getPropertyValue("--ink").trim(), cursor: css.getPropertyValue("--accent").trim() } });
  const fit = new FitAddon.FitAddon(); t.loadAddon(fit); t.open(holder); fit.fit();
  const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws/term/" + s.session_id);
  ws.binaryType = "arraybuffer";
  const size = () => { try { fit.fit(); if (ws.readyState === 1) ws.send(JSON.stringify({ t: "r", c: t.cols, r: t.rows })); } catch (_) {} };
  ws.onopen = () => { size(); t.focus(); };
  ws.onmessage = (e) => { if (typeof e.data === "string") { try { const j = JSON.parse(e.data); if (j.error) t.write("\r\n" + j.error + "\r\n"); } catch (_) {} } else t.write(new Uint8Array(e.data)); };
  ws.onclose = () => t.write("\r\n\x1b[2m[disconnected]\x1b[0m\r\n");
  t.onData((d) => { if (ws.readyState === 1) ws.send(new TextEncoder().encode(d)); });
  const ro = new ResizeObserver(size); ro.observe(holder);
  m.onclose = () => { ro.disconnect(); try { ws.close(); } catch (_) {} t.dispose(); };
}

// ---- New session ---------------------------------------------------------
async function newSession() {
  let o; try { o = await api("/api/options"); } catch (e) { return toast(e.message, true); }
  const ag = o.agents[0]; const pick = { agent: ag.name, agent_name: "", model: "", effort: "", cwd: (o.folders[0] && o.folders[0].cwd) || o.roots[0] || "" };
  const m = modal("New session", "narrow");
  const field = (label, node) => { m.body.appendChild(el("div", "label flabel", label)); m.body.appendChild(node); return node; };
  const chips = (key, options, onpick) => { const row = el("div", "picker");
    options.forEach(([value, label, title]) => { const c = el("button", "pchip", label); if (title) c.title = title;
      c.setAttribute("aria-pressed", String(pick[key] === value));
      c.addEventListener("click", () => { pick[key] = value; row.querySelectorAll(".pchip").forEach((x) => x.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); if (onpick) onpick(value); });
      row.appendChild(c); });
    return row; };
  field("Agent", chips("agent", o.agents.map((a) => [a.name, "#" + a.name])));
  if (ag.named_agents.length) field("Named agent", chips("agent_name", [["", "None"]].concat(ag.named_agents.map((n) => [n, n]))));
  // "Default" adds no flag: the session gets whatever Claude Code would give it.
  const main = ag.models.filter((x) => x.main), rest = ag.models.filter((x) => !x.main);
  const mrow = field("Model", chips("model", [["", "Default"]].concat(main.map((x) => [x.id, x.label]))));
  if (rest.length) { const more = el("button", "pchip ghost", "More"); more.addEventListener("click", () => { more.remove();
      rest.forEach((x) => { const c = el("button", "pchip", x.label); c.setAttribute("aria-pressed", "false");
        c.addEventListener("click", () => { pick.model = x.id; mrow.querySelectorAll(".pchip").forEach((y) => y.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); }); mrow.appendChild(c); }); });
    mrow.appendChild(more); }
  if (!ag.models.length) mrow.appendChild(el("span", "cmeta", "Claude Code's model list could not be read."));
  field("Effort", chips("effort", [["", "Default"]].concat(ag.efforts.map((e) => [e, e]))));
  const path = el("input", "finput"); path.value = pick.cwd; path.spellcheck = false;
  const frow = field("Folder", el("div", "picker"));
  o.folders.slice(0, 14).forEach((f) => { const c = el("button", "pchip", f.project); c.title = f.cwd; c.setAttribute("aria-pressed", String(f.cwd === pick.cwd));
    c.addEventListener("click", () => { path.value = f.cwd; frow.querySelectorAll(".pchip").forEach((x) => x.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); if (!name.value) name.placeholder = f.project; });
    frow.appendChild(c); });
  m.body.appendChild(path);
  const name = field("Name", el("input", "finput")); name.placeholder = "a short session name"; name.maxLength = 80;
  const pc = composer("what the session should do first (leave empty to open it and wait)"); field("Prompt", pc.wrap); m.onclose = () => pc.clear();
  const timer = btn("Timer", "off"); timer.title = notYet(6); timer.setAttribute("aria-disabled", "true"); const left = el("div", "fleft"); left.appendChild(timer); m.foot.appendChild(left);
  const body = () => ({ agent: pick.agent, agent_name: pick.agent_name, model: pick.model, effort: pick.effort, cwd: path.value.trim(), name: name.value.trim(), prompt: pc.text() });
  const go = async (pathname, done) => { if (pc.busy()) return toast("An attachment is still uploading."); try { await post(pathname, body()); m.close(); toast(done); await load(); await poll(); } catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  m.foot.appendChild(btn("Cancel", "", () => m.close()));
  m.foot.appendChild(btn("Sprint", "", () => go("/api/plans", "Filed on the sprint plan.")));
  m.foot.appendChild(btn("Launch", "primary", () => go("/api/launch", "Launching. It appears as live in a few seconds.")));
  name.focus();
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
$("q").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { state.q = $("q").value;
  if (state.tab === "sprint") filterCards(); else load(); }, 220); });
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
