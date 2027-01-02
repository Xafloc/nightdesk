"use strict";
// Nightdesk page. No build step. Data goes into the DOM with textContent only.

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text; return e; };
const DASH = "–";   // "no reading" is a real state

// Tabs, in order. `phase` marks a screen that is not built yet: it is shown, but inactive.
const TABS = [
  { id: "sprint", label: "Now", search: "search the board" },   // id stays "sprint": saved #sprint links
  { id: "chief", label: "Chief", search: "search the whiteboard, every day" },
  { id: "sessions", label: "Sessions", search: "search sessions", deep: true },
  { id: "projects", label: "Projects", search: "search projects" },
  { id: "heatmap", label: "Heatmap", search: "days you typed…" },
  { id: "admin", label: "Admin", search: "search settings" },
];
// The page opens on the whiteboard: "what needs me now". A device that last used Now opens there instead. A link
// with a tab in it (#sessions, a notification's #q=...) still wins.
const LANDING = ["chief", "sprint"];
function landingTab() { const t = localStorage.getItem("nightdesk.tab"); return LANDING.includes(t) ? t : "chief"; }
// A first visit (no saved tab, no link) lands on Chief, but with no chief and nothing on the board that is an empty
// page, so the first board read moves it to Now. Not saved: once a chief or a line exists, Chief is the landing again.
// BOARD_LISTS is every list board.view returns but `days` (a test checks).
const BOARD_LISTS = ["waiting", "in_window", "parked", "answered", "signing_in", "yours", "in_process", "waiting_others", "done", "notes", "rules", "following"];
function emptyBoard(v) { return !v.chief && BOARD_LISTS.every((k) => !(v[k] || []).length); }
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
  { id: "folder", label: "Projects" },
  { id: "broadcast", label: "Broadcast to live sessions" },
  { id: "mail", label: "Agent mail" },
  { id: "chat", label: "Quick chat" },
];

const COLUMNS = [   // the Sessions table; `sort` is the key the server accepts
  { id: "agent", label: "Agent" }, { id: "name", label: "Name", sort: "name", left: true },
  { id: "status", label: "Status", sort: "status" }, { id: "resume", label: "Resume" },
  { id: "project", label: "Project", sort: "project" }, { id: "model", label: "Model", sort: "model" },
  { id: "turns", label: "Turns", sort: "turns" }, { id: "context", label: "Context", sort: "context" },
  { id: "created", label: "Created", sort: "created" }, { id: "modified", label: "Modified", sort: "modified" },
];
// The workspace filter: null = every workspace, "none" = Unassigned, or a workspace id. Kept per browser.
const savedWs = (() => { const v = localStorage.getItem("nightdesk.ws"); return v === null || v === "" ? null : v === "none" ? "none" : Number(v); })();
const wsVal = () => state.ws === null ? "" : String(state.ws);
const wsAmp = () => state.ws === null ? "" : "&ws=" + encodeURIComponent(wsVal());
const wsById = (id) => state.workspaces.find((w) => w.id === id) || null;
const state = { ws: savedWs, workspaces: [], unassigned: { live: 0, projects: 0 }, tab: landingTab(), firstLook: !LANDING.includes(localStorage.getItem("nightdesk.tab")), q: "", deep: false, live: false, noise: false, sort: "", desc: true,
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
    const b = el("button", "tab" + (t.phase ? " off" : ""), t.label); b.setAttribute("role", "tab"); b.dataset.tab = t.id;
    b.setAttribute("aria-selected", String(t.id === state.tab));
    if (t.phase) { b.setAttribute("aria-disabled", "true"); b.title = notYet(t.phase); }
    else b.addEventListener("click", () => goTab(t.id));
    tabs.appendChild(b);
  });
  markChiefTab();
  const tab = TABS.find((t) => t.id === state.tab);
  $("q").placeholder = tab.search || "search"; $("q").disabled = false;
  $("deep").hidden = !tab.deep;

  const rounds = $("rounds"); rounds.textContent = "";
  ROUNDS.forEach((r) => {
    const b = el("button", "round " + (r.cls || "") + (r.phase ? " off" : "")); b.appendChild(icon(r.id));
    b.setAttribute("aria-label", r.label); b.title = r.phase ? r.label + ". " + notYet(r.phase) : r.label; b.dataset.round = r.id;
    if (r.phase) b.setAttribute("aria-disabled", "true");
    else if (r.id === "refresh") b.addEventListener("click", async () => { await load(); await poll(); });
    else if (r.id === "plus") b.addEventListener("click", () => newSession());
    else if (r.id === "folder") b.addEventListener("click", () => goTab("projects"));
    else if (r.id === "broadcast") b.addEventListener("click", () => broadcast());
    else if (r.id === "mail") b.addEventListener("click", () => mailLog());
    else if (r.id === "chat") b.addEventListener("click", () => quickChat());
    rounds.appendChild(b);
  });
  drawSwitches();
}
function setWs(v) { state.ws = v; localStorage.setItem("nightdesk.ws", v === null ? "" : String(v)); state.digest = null;
  $("desks").dataset.key = ""; $("usage").dataset.key = ""; drawWsBar(); load(); poll(); }
const wsLabel = (id) => id === null || id === "none" ? "Unassigned" : (wsById(id) || { name: "?" }).name;
function wsTag(id, title) {
  const w = id === null || id === undefined ? null : wsById(id);
  const t = el("span", "wstag", w ? w.name : "Unassigned"); if (w) t.style.setProperty("--ws", w.colour); else t.classList.add("none");
  if (title) t.title = title; return t;
}
function drawWsBar() {
  const bar = $("wsbar"); bar.textContent = ""; bar.appendChild(el("span", "label", "Workspace"));
  const chip = (value, label, colour, live, title) => { const b = el("button", "wschip"); b.setAttribute("aria-pressed", String(state.ws === value));
    if (colour) { const d = el("i", "wsdot"); d.style.background = colour; b.appendChild(d); }
    b.appendChild(document.createTextNode(label)); if (live) b.appendChild(el("span", "wslive", String(live)));
    if (title) b.title = title; b.addEventListener("click", () => setWs(value));
    if (value !== null) dropTarget(b, value === "none" ? null : value, ["project", "session"]); bar.appendChild(b); };
  chip(null, "All", null, 0, "Every workspace");
  state.workspaces.forEach((w) => chip(w.id, w.name, w.colour, w.live, w.projects + " projects · " + w.live + " live"));
  if (state.unassigned.projects || state.ws === "none") chip("none", "Unassigned", "#5a5852", state.unassigned.live, state.unassigned.projects + " projects not filed in a workspace");
  const add = el("button", "wschip ghost", "+"); add.title = "New workspace"; add.addEventListener("click", () => newWorkspace()); bar.appendChild(add);
}
async function newWorkspace() {
  const m = modal("New workspace", "small"); const name = el("input", "finput"); name.placeholder = "e.g. Personal, a client's name"; name.maxLength = 40; m.body.appendChild(name);
  const go = async () => { try { const r = await post("/api/workspaces", { name: name.value }); m.close(); await poll(); setWs(r.id); toast("Created. File projects into it from the Projects tab."); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  m.foot.appendChild(btn("Cancel", "", () => m.close())); m.foot.appendChild(btn("Create", "primary", go)); name.focus();
}
// Resolves to a workspace id, null (Unassigned, or "follow its project" when allowFollow), or undefined when cancelled.
function pickWorkspace(title, current, allowFollow) {
  return new Promise((resolve) => {
    const m = modal(title, "small"); let done = false; m.onclose = () => { if (!done) resolve(undefined); };
    const pickOne = (v) => { done = true; m.close(); resolve(v); };
    const list = el("div", "wslist");
    state.workspaces.forEach((w) => { const b = el("button", "wschip big"); b.setAttribute("aria-pressed", String(current === w.id));
      const d = el("i", "wsdot"); d.style.background = w.colour; b.appendChild(d); b.appendChild(document.createTextNode(w.name));
      b.addEventListener("click", () => pickOne(w.id)); list.appendChild(b); });
    const none = el("button", "wschip big", allowFollow ? "Follow its project" : "Unassigned"); none.setAttribute("aria-pressed", String(current === null));
    none.addEventListener("click", () => pickOne(null)); list.appendChild(none);
    if (!state.workspaces.length) m.body.appendChild(el("p", "ctext", "There are no workspaces yet. Create one with the + in the workspace bar."));
    m.body.appendChild(list); m.foot.appendChild(btn("Cancel", "", () => m.close()));
  });
}
function workspaceAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "A workspace groups projects. A session belongs to its project's workspace unless you move that one session. A project nobody has filed is Unassigned."));
  api("/api/workspaces").then((r) => {
    const reload = async () => { await poll(); workspaceAdmin(body); };
    const call = async (id, b) => { try { await post("/api/workspaces/" + id, b); } catch (e) { toast(e.message, true); } await reload(); };
    r.workspaces.forEach((w, i) => {
      const row = el("div", "wsrow" + (w.archived ? " archived" : ""));
      const c = el("input"); c.type = "color"; c.value = w.colour || "#888888"; c.title = "Colour"; c.addEventListener("change", () => call(w.id, { colour: c.value })); row.appendChild(c);
      const n = el("input", "finput"); n.value = w.name; n.maxLength = 40; n.addEventListener("change", () => call(w.id, { name: n.value })); row.appendChild(n);
      row.appendChild(el("span", "cmeta", w.projects + " projects · " + w.live + " live"));
      const up = btn("↑", "tiny", () => call(w.id, { move: -1 })); up.disabled = i === 0; up.title = "Move up"; row.appendChild(up);
      const dn = btn("↓", "tiny", () => call(w.id, { move: 1 })); dn.disabled = i === r.workspaces.length - 1; dn.title = "Move down"; row.appendChild(dn);
      const push = btn(w.allow_push ? "night may push" : "night never pushes", "tiny" + (w.allow_push ? " primary" : ""), () => call(w.id, { allow_push: !w.allow_push }));
      push.title = "Whether night work in this workspace may push its own night branch. It never pushes the default branch, and never deploys."; row.appendChild(push);
      const priv = btn(w.private ? "private on phone" : "shown on phone", "tiny" + (w.private ? " primary" : ""), () => call(w.id, { private: !w.private }));
      priv.title = "Private: a notification about this workspace says only that something waits in it, never what. Use it for client or personal work."; row.appendChild(priv);
      row.appendChild(btn(w.archived ? "Unarchive" : "Archive", "tiny", () => call(w.id, { archived: !w.archived })));
      row.appendChild(btn("Delete", "tiny danger", async () => { if (await confirmBox("Delete the workspace " + w.name + "? Only an empty workspace can be deleted.", "Delete", true)) call(w.id, { delete: true }); }));
      body.appendChild(row);
    });
    const add = el("div", "wsrow"); const name = el("input", "finput"); name.placeholder = "new workspace name"; name.maxLength = 40; add.appendChild(name);
    add.appendChild(btn("Add", "primary", async () => { try { await post("/api/workspaces", { name: name.value }); } catch (e) { return toast(e.message, true); } reload(); }));
    body.appendChild(add);
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}
// ---- drag and drop between workspaces (desktop; on a phone the workspace tags do the same) ----
const DRAG = { project: "application/x-nightdesk-project", session: "application/x-nightdesk-session" };
function draggable(node, kind, value, label) {
  node.draggable = true;
  node.addEventListener("dragstart", (e) => { e.dataTransfer.setData(DRAG[kind], value); e.dataTransfer.setData("text/plain", label);
    e.dataTransfer.effectAllowed = "move"; document.body.classList.add("dragging", "drag-" + kind); node.classList.add("lifted"); });
  node.addEventListener("dragend", () => { document.body.classList.remove("dragging", "drag-project", "drag-session"); node.classList.remove("lifted");
    document.querySelectorAll(".dropping").forEach((x) => x.classList.remove("dropping")); });
}
// target: a node that accepts drops for one workspace (an id, or null for Unassigned).
function dropTarget(node, wsid, kinds) {
  const accepts = (e) => kinds.some((k) => e.dataTransfer.types.includes(DRAG[k]));
  node.addEventListener("dragover", (e) => { if (accepts(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; node.classList.add("dropping"); } });
  node.addEventListener("dragleave", (e) => { if (!node.contains(e.relatedTarget)) node.classList.remove("dropping"); });
  node.addEventListener("drop", async (e) => {
    if (!accepts(e)) return; e.preventDefault(); node.classList.remove("dropping");
    const cwd = e.dataTransfer.getData(DRAG.project), sid = e.dataTransfer.getData(DRAG.session);
    try {
      if (cwd && kinds.includes("project")) { await post("/api/projects/move", { cwd, workspace_id: wsid });
        toast(cwd.replace(/^.*\//, "") + " moved to " + wsLabel(wsid) + ". Its sessions follow."); }
      else if (sid && kinds.includes("session")) { await post("/api/sessions/" + sid + "/workspace", { workspace_id: wsid });
        toast("Session moved to " + wsLabel(wsid) + " on its own. Its project stays where it is."); }
      await poll(); await load();
    } catch (err) { if (err.message !== "signed out") toast(err.message, true); }
  });
}
function goTab(id, q) { if (location.hash !== "#" + id) history.replaceState(null, "", "#" + id); state.tab = id; state.firstLook = false;
  if (LANDING.includes(id)) localStorage.setItem("nightdesk.tab", id); state.q = q || ""; $("q").value = state.q; state.deep = false; drawFrame(); load(); }
function drawUsage(agents) {
  const u = $("usage"); u.textContent = "";
  const lg = el("div", "legend"); const a = el("div", "u"); a.appendChild(el("i")); a.appendChild(document.createTextNode("Used"));
  const b = el("div", "t"); b.appendChild(el("i")); b.appendChild(document.createTextNode("Time")); lg.appendChild(a); lg.appendChild(b); u.appendChild(lg);
  agents.forEach((ag) => {
    const cell = el("div", "ucell"); cell.appendChild(el("span", "who", ag.short));
    const wins = el("div", "wins");
    if (ag.totals) {   // a second agent (Grok): its own per-turn totals; no plan limit is reported, so no bar
      ag.totals.forEach((t) => { const row = el("div", "uwin utot"); row.appendChild(el("span", "wl", t.label));
        row.appendChild(el("span", "unote", totalsWords(t))); row.title = totalsTitle(t); wins.appendChild(row); });
      const n = el("div", "unote", "no plan limit reported; see grok.com"); wins.appendChild(n);
      cell.appendChild(wins); u.appendChild(cell); return;
    }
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
// A second agent's totals (budget.totals): tokens and cost as it reported them; a turn with no figure is unknown.
function totalsWords(t) {
  if (!t.turns) return "no turns";
  const tk = t.unknown_tokens === t.turns ? "tokens unknown" : tokens(t.tokens) + " tok" + (t.unknown_tokens ? "+" : "");
  const c = t.unknown_cost === t.turns ? "cost unknown" : "$" + t.cost.toFixed(2) + (t.unknown_cost ? "+" : "");
  return tk + " · " + c;
}
function totalsTitle(t) {
  return t.turns + " turn" + (t.turns === 1 ? "" : "s") + " in the last " + (t.label === "5h" ? "5 hours" : "7 days") + ": "
    + (t.tokens || 0).toLocaleString() + " tokens (input, output and cache writes), " + (t.cache_read || 0).toLocaleString()
    + " cache reads, $" + (t.cost || 0).toFixed(4) + (t.unknown_tokens || t.unknown_cost ? ". " + Math.max(t.unknown_tokens, t.unknown_cost) + " turn(s) reported no figure: the totals are at least this." : ".");
}
function usageText() {
  const agents = (state.shell && state.shell.agents) || []; const out = [];
  agents.forEach((ag) => {
    out.push(ag.display);
    if (ag.totals) { ag.totals.forEach((t) => out.push("  " + t.label + ": " + totalsWords(t))); out.push("  No plan limit is reported; see grok.com."); return; }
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
  const d = $("desks"); const key = JSON.stringify(desks.map((x) => [x.name, x.role, x.lit, x.problem, x.session_id]));
  if (d.dataset.key === key) return; d.dataset.key = key; d.textContent = "";
  if (!desks.length) d.appendChild(el("span", "unote", "no desks yet"));
  desks.forEach((x, i) => {
    if (i > 0 && desks[i - 1].role && !x.role) d.appendChild(el("span", "deskgap"));   // roles, then projects
    const c = el("button", "desk" + (x.role ? " role" : "") + (x.lit ? " lit" : "") + (x.problem ? " problem" : ""), x.name);
    c.title = x.problem ? "Could not be started: " + x.problem : x.lit ? "At its desk. Click to open."
      : x.session_id ? "Away. Click to call it back to its desk." : "Not called in yet. Click to call it to its desk.";
    c.addEventListener("click", async () => {
      if (x.lit) return interact(x.session_id);
      if (x.role) {
        const first = !x.session_id;
        if (!(await confirmBox(first ? "Call the " + x.role + " agent to its desk? A new conversation starts as that agent, greets you in one line and waits."
          : "Call " + x.name + " back to its desk? Its conversation is resumed where it stopped.", first ? "Call it in" : "Resume"))) return;
        return act(() => post("/api/desks/" + encodeURIComponent(x.role) + "/call"), first
          ? "Called in. If Claude Code asks whether to trust the office folder, open its terminal to answer." : "Coming back to its desk.");
      }
      if (x.session_id && await confirmBox("Call " + x.name + " back to its desk? Its conversation is resumed where it stopped.", "Resume")) await resumeSession(x.session_id);
    });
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
  const r = el("div", "tr" + (BUSY.has(word) ? " busy" : "")); draggable(r, "session", s.session_id, titleOf(s));
  r.dataset.sid = s.session_id; r.tabIndex = 0;
  const a = el("div", "td agent"); a.appendChild(el("span", "tag", "#" + s.agent)); r.appendChild(a);
  const n = el("div", "td name", titleOf(s)); n.title = titleOf(s);
  if (state.ws === null && s.workspace_id && wsById(s.workspace_id)) { const d = el("i", "wsdot"); d.style.background = wsById(s.workspace_id).colour; d.title = wsById(s.workspace_id).name; n.prepend(d); }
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
    const r = await api("/api/search?q=" + encodeURIComponent(state.q) + wsAmp());
    rows = r.hits.map((h) => rowFor(h, h.snippet)); total = rows.length;
    noteText = rows.length ? "matches inside conversations, newest first" : "Nothing in any conversation matches that.";
  } else {
    const p = new URLSearchParams({ ws: wsVal(), q: state.q, scope: state.live ? "live" : "all", noise: state.noise ? "1" : "0",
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
  try { await ({ chief: loadBoard, sessions: loadSessions, sprint: loadSprint, projects: loadProjects, heatmap: loadHeatmap, admin: loadAdmin })[state.tab]();
    if (state.tab === "admin" && state.q.trim()) filterAdmin(); }
  catch (e) { if (e.message !== "signed out") { $("content").textContent = ""; $("content").appendChild(el("div", "empty", e.message)); } }
}
// The poll repaints the frame and the status pills in place. It never rebuilds the table under an open row.
async function poll() {
  if ($("app").hidden || document.hidden) return;
  try {
    const r = await api("/api/shell?ws=" + encodeURIComponent(wsVal())); state.shell = r;
    const wkey = JSON.stringify([r.workspaces, r.unassigned]);
    if (wkey !== state.wkey) { state.wkey = wkey; state.workspaces = r.workspaces; state.unassigned = r.unassigned;
      if (typeof state.ws === "number" && !wsById(state.ws)) { setWs(null); return; } drawWsBar(); }
    const skey = JSON.stringify(r.switches); if ($("switches").dataset.key !== skey) { $("switches").dataset.key = skey; drawSwitches(); }
    const ukey = JSON.stringify(r.agents.map((a) => [a.usage.windows, a.totals || null]));
    if ($("usage").dataset.key !== ukey) { $("usage").dataset.key = ukey; drawUsage(r.agents); }
    drawOffice(r.office);
    if (window.drawTower) window.drawTower(r.live);   // floor.js: the Night Office
    const byId = new Map(r.live.map((s) => [s.session_id, s]));
    document.querySelectorAll(".pill[data-sid]").forEach((p) => {
      const s = byId.get(p.dataset.sid); const word = s ? pillFor(s) : "ended";
      if (p.textContent !== word) { p.textContent = word; p.className = "pill " + (word === "starting" ? "live" : word);
        const row = p.closest(".tr, .scard"); if (row) row.classList.toggle("busy", BUSY.has(word)); }
    });
    document.querySelectorAll("[data-ctx]").forEach((c) => { const s = byId.get(c.dataset.ctx); if (s) fillCtx(c, s); });
    markChiefTab(r.waiting);
    // Windows sit on top of the page, so the view behind one can redraw safely.
    if (state.tab === "chief") refreshBoard();
    if (state.digest !== null && r.digest !== state.digest && !(state.deep && state.q)
        && (state.tab === "sprint" || state.tab === "sessions")) await load();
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
  // Remember the size the person dragged a resizable window to, per kind of window.
  const kind = ["wide", "narrow", "term"].find((k) => (cls || "").split(" ").includes(k));
  let sizer = null;
  if (kind && innerWidth > 820) {
    const key = "nightdesk.size." + kind;
    try { const sz = JSON.parse(localStorage.getItem(key) || "null");
      if (sz) { box.style.width = Math.min(sz.w, innerWidth * 0.98) + "px"; box.style.height = Math.min(sz.h, innerHeight * 0.96) + "px"; } } catch (_) {}
    let first = true;
    sizer = new ResizeObserver(() => { if (first) { first = false; return; }
      localStorage.setItem(key, JSON.stringify({ w: box.offsetWidth, h: box.offsetHeight })); });
    sizer.observe(box);
  }
  // `guard`: asked before a close that was not forced (Done, Escape, the backdrop); false keeps the window open, so
  // nothing typed in it is gone before its own question is answered (a project's card and its unsaved note)
  const m = { veil, box, head, body, foot, onclose: null, guard: null, close(force) { if (!veil.isConnected) return;
    if (force !== true && m.guard && m.guard() === false) return; if (sizer) sizer.disconnect(); veil.remove(); setTimeout(refreshView, 0); document.removeEventListener("keydown", esc); if (m.onclose) m.onclose(); } };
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
    if (file.size > UPLOAD_MAX_MB * 1048576) return toast((file.name || "That file") + " is " + sizeText(file.size) + ", over the " + UPLOAD_MAX_MB + " MB upload limit.", true);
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

// ---- Now (id "sprint"): Up next, Pick up again, In process -----------------
function chipRow(items) { const r = el("div", "crow"); items.forEach((i) => i && r.appendChild(i)); return r; }
function sessionCard(s) {
  const word = pillFor(s); const live = word !== "ended";
  const c = el("div", "scard" + (BUSY.has(word) ? " busy" : "")); c.dataset.search = (titleOf(s) + " " + (s.project || "")).toLowerCase();
  draggable(c, "session", s.session_id, titleOf(s));
  const top = el("div", "ctop"); top.appendChild(el("span", "tag", "#" + s.agent));
  if (state.ws === null && s.workspace_id) top.appendChild(wsTag(s.workspace_id));
  if (s.standing) top.appendChild(el("span", "tag solid", s.role || "desk"));
  // a model of its own is recorded with no tier name: "custom", as its Interact window says
  if (s.tier || s.tier_note || s.tier_model) { const t = el("span", "tag white", (s.tier || (s.tier_model ? "custom" : "tier")) + (s.tier_note ? " *" : ""));
    t.title = "Model tier (nd tiers)" + (s.tier_note ? ": " + s.tier_note : ""); top.appendChild(t); }
  if (s.parent_session_id) { const w = el("span", "tag white", "worker of " + (s.parent_name || "a session")); w.title = "Started by another session"; top.appendChild(w); }
  if (s.managed === false) { const o = el("span", "tag white", "outside"); o.title = "Running in a terminal outside Nightdesk. You can read it here; to reply, end it or open its terminal, move it in."; top.appendChild(o); }
  const p = pill(s); const why = endedWhy(s); if (why) p.title = why; p.classList.add("right"); top.appendChild(p); c.appendChild(top);
  c.appendChild(el("div", "ctitle", titleOf(s)));
  const cx = el("div", "cctx"); cx.appendChild(ctx(s)); c.appendChild(cx);
  c.appendChild(el("div", "cline", [s.project, shortModel(s.model), live ? (s.activity || "activity unknown") : "ended", ago(s.last_seen)].filter((x) => x && x !== DASH).join(" · ")));
  if (s.starting_note) c.appendChild(el("div", "cnote", s.starting_note));
  const now = state.shell && state.shell.live.find((x) => x.session_id === s.session_id);
  if (now && now.prompt) c.appendChild(promptBlock(s.session_id, now.prompt));
  const open = btn("Open", live ? "primary" : "", () => interact(s.session_id));
  if (live && s.managed === false) c.appendChild(chipRow([open, btn("Move into Nightdesk", "", () => adoptSession(s))]));
  else if (live) c.appendChild(chipRow([open, btn("Terminal", "", () => terminal(s)), btn(s.standing ? "Break time" : "End", "danger", () => endSession(s))]));
  else c.appendChild(chipRow([btn("Resume", "primary", () => resumeSession(s.session_id)), open,
    btn("Done", "", () => act(() => post("/api/sessions/" + s.session_id + "/archive"), "Filed. It stays in Sessions under Show noise."))]));
  return c;
}
// What a queued or timed start will start on: its tier ("Auto": the project's, else the role's), and any model or
// effort picked with it.
const tierWord = (t) => !t ? "Auto" : t === "default" ? "Default" : t[0].toUpperCase() + t.slice(1);
// as tiers.launch_opts resolves it: a named tier (Light to Premium) keeps the half not picked; on Auto or Default a
// picked model or effort is used on its own
const startsOn = (r) => { const picked = [r.model ? shortModel(r.model) : null, r.effort].filter(Boolean);
  const named = r.tier && r.tier !== "default";
  return picked.length && !named ? picked.join(" ") + " only" : [tierWord(r.tier)].concat(picked).join(" "); };
function planCard(p) {
  const c = el("div", "scard"); c.dataset.search = (p.name + " " + p.project).toLowerCase();
  const top = el("div", "ctop"); top.appendChild(el("span", "tag", "#claude")); top.appendChild(el("span", "tag white", "planned"));
  top.appendChild(el("span", "cmeta right", p.words + (p.words === 1 ? " word" : " words"))); c.appendChild(top);
  c.appendChild(el("div", "ctitle", p.name));
  c.appendChild(el("div", "cline", "opens in " + p.project + " · " + startsOn(p)));
  c.appendChild(chipRow([
    btn("Start", "primary", () => act(() => post("/api/plans/" + p.id), "Starting. It appears as live in a few seconds.")),
    btn("Cancel", "", async () => { if (await confirmBox("Remove the card “" + p.name + "” from the plan?", "Remove", true))
      await act(() => api("/api/plans/" + p.id, { method: "DELETE", headers: { "Content-Type": "application/json" } })); }),
    btn("Prompt", "", () => { const m = modal("Prompt", "small"); m.body.appendChild(el("pre", "ptext", p.prompt || "(no prompt: the session opens and waits)")); m.foot.appendChild(btn("Close", "", () => m.close())); }),
  ]));
  return c;
}
async function loadSprint() {
  const [plans, all, clk] = await Promise.all([api("/api/plans?ws=" + wsVal()), api("/api/sessions?limit=80" + wsAmp()), api("/api/clock")]);
  const timed = clk.routines.filter((r) => r.kind === "launch" && r.sched === "once" && r.enabled);
  const live = all.sessions.filter((s) => s.status === "live" || s.status === "starting");
  const ended = all.sessions.filter((s) => s.status !== "live" && s.status !== "starting").slice(0, 20);
  const order = (a, b) => (BUSY.has(pillFor(b)) - BUSY.has(pillFor(a)));
  if (state.needsMe) live.sort(order);
  const main = $("content"); main.textContent = ""; const cols = el("div", "sprint");
  const col = (label, n, extra, cards, empty) => { const c = el("div", "scol"); const h = el("div", "heading");
    const l = el("span", "label", label); l.appendChild(el("span", "n", String(n))); h.appendChild(l); if (extra) h.appendChild(extra); c.appendChild(h);
    cards.forEach((x) => c.appendChild(x)); if (!cards.length) c.appendChild(el("div", "empty", empty)); return c; };
  const sorts = el("div", "sorts"); sorts.appendChild(toggleBtn("Needs me first", "needsMe", "Working and waiting sessions at the top"));
  const next = col("Up next", timed.length + plans.plans.length, null, timed.map(timedCard).concat(plans.plans.map(planCard)),
    "Nothing up next. The plus button queues a card here or launches a session.");
  if (ended.length) { const h = el("div", "heading again"); const l = el("span", "label", "Pick up again");
    l.appendChild(el("span", "n", String(ended.length))); h.appendChild(l); h.title = "Sessions that stopped; Resume carries on the same conversation";
    next.appendChild(h); ended.forEach((s) => next.appendChild(sessionCard(s))); }
  cols.appendChild(next);
  cols.appendChild(col("In process", live.length, sorts, live.map(sessionCard), "No session is running."));
  main.appendChild(cols); filterCards();
}
function filterCards() {
  const q = state.q.trim().toLowerCase();
  document.querySelectorAll(".scard, .ptile").forEach((c) => { c.hidden = !!q && !c.dataset.search.includes(q); });
}

// What the owner typed, with anything pasted (mail, logs, someone else's words) set apart in a
// marked block. Claude Code records a paste as <pasted_content id="…">…</pasted_content id="…">;
// the stored text keeps the tags, because they are the only sign it was not typed.
const PASTE = /<pasted_content(?:\s+id="[^"\n]*")?\s*>([\s\S]*?)(?:<\/pasted_content(?:\s+id="[^"\n]*")?\s*>|$)/g;
function userText(text) {
  const f = document.createDocumentFragment(); let at = 0, m; PASTE.lastIndex = 0;
  while ((m = PASTE.exec(text || ""))) {
    const before = text.slice(at, m.index).replace(/^\n+|\n+$/g, ""); if (before) f.appendChild(document.createTextNode(before));
    const p = el("div", "pasted"); p.appendChild(el("span", "plabel", "pasted")); p.appendChild(document.createTextNode(m[1].replace(/^\n+|\n+$/g, "")));
    f.appendChild(p); at = PASTE.lastIndex; if (m[0].length === 0) break; }
  const rest = (text || "").slice(at).replace(/^\n+/, ""); if (rest) f.appendChild(document.createTextNode(rest));
  return f;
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
    sess = d.session; const live = sess.status === "live" || sess.status === "starting";
    const pics = d.shown || [], docs = d.shared || [], media = d.media || [];
    const key = JSON.stringify([d.turns.length && d.turns[d.turns.length - 1].id, d.turns.length, pics.map((p) => p.id), docs.map((x) => x.id), sess.status, sess.activity, sess.context_pct, d.pending.map((p) => [p.id, p.note]), sess.prompt && sess.prompt.hash, sess.tier_info]);
    if (key === lastKey && !force) return; lastKey = key;
    sub.textContent = ""; sub.appendChild(el("span", "tag", "#" + sess.agent)); sub.appendChild(el("span", "ititle", titleOf(sess)));
    const wb = el("button", "wsbtn"); wb.appendChild(wsTag(sess.workspace_id)); if (sess.workspace_override !== null) wb.appendChild(el("span", "cmeta", " moved on its own"));
    wb.title = "Move this session to another workspace"; wb.addEventListener("click", async () => {
      const to = await pickWorkspace("Move this session to", sess.workspace_override === null ? undefined : sess.workspace_override, true);
      if (to === undefined) return;
      try { await post("/api/sessions/" + sid + "/workspace", { workspace_id: to }); toast(to === null ? "It follows its project again." : "Moved to " + wsLabel(to) + "."); refresh(true); load(); }
      catch (e) { toast(e.message, true); } });
    sub.appendChild(wb);
    const r = el("span", "iright"); r.appendChild(ctx(sess)); r.appendChild(pill(sess));
    const nfiles = pics.length + docs.length + media.length;
    if (nfiles) { const fb = btn("Files · " + nfiles, "tiny", () => {
        const fm = modal("Shared by " + titleOf(sess), "narrow");
        fm.body.appendChild(filesList(pics.map((p) => Object.assign({ type: "picture" }, p)).concat(docs.map((x) => Object.assign({ type: "doc" }, x)))
          .concat(media.map((x) => Object.assign({ type: "media" }, x))).sort((a, b) => (a.ts < b.ts ? 1 : -1)), false));
        fm.foot.appendChild(btn("Close", "", () => fm.close())); });
      fb.title = "Every picture and document this session showed you"; r.appendChild(fb); }
    if (d.earlier) r.appendChild(btn("Show earlier", "tiny", () => { limit += 40; refresh(true); })); sub.appendChild(r);
    const atBottom = convo.scrollHeight - convo.scrollTop - convo.clientHeight < 60;
    convo.textContent = "";
    if (!d.turns.length) convo.appendChild(el("div", "empty", "Nothing has been said in this session yet."));
    // Pictures the session showed (nd show) sit among the turns by time; older than the shown turns, left out.
    const from = d.earlier && d.turns.length ? d.turns[0].ts || "" : "";
    const items = d.turns.map((t) => ({ ts: t.ts || "", t })).concat(pics.filter((p) => p.ts >= from).map((p) => ({ ts: p.ts, p })))
      .concat(docs.filter((x) => x.ts >= from).map((x) => ({ ts: x.ts, doc: x })))
      .concat(media.filter((x) => x.ts >= from).map((x) => ({ ts: x.ts, med: x })));
    items.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
    items.forEach(({ t, p, doc, med }) => {
      if (doc) { convo.appendChild(sharedDoc(doc)); return; }
      if (med) { convo.appendChild(sharedMedia(med)); return; }
      if (p) { const div = el("div", "turn assistant shown"); div.appendChild(el("span", "label", "The session showed you " + ago(p.ts)));
        const a = el("a"); a.href = "/api/shown/" + p.id; a.target = "_blank"; a.rel = "noopener noreferrer";
        const img = el("img", "shownimg"); img.src = "/api/shown/" + p.id; img.alt = p.caption || "A picture from the session";
        img.addEventListener("load", () => { if (atBottom || force) convo.scrollTop = convo.scrollHeight; });   // it grows after the first scroll
        a.appendChild(img); div.appendChild(a); if (p.caption) div.appendChild(el("div", "cmeta", p.caption)); convo.appendChild(div); return; }
      const div = el("div", "turn " + t.role);
      div.appendChild(el("span", "label", (t.role === "user" ? "You" : "The session") + " " + ago(t.ts)));
      if (t.role === "assistant") div.appendChild(md(t.text)); else div.appendChild(userText(t.text));
      convo.appendChild(div); });
    if (atBottom || force) convo.scrollTop = convo.scrollHeight;
    activity.textContent = sess.status === "starting" ? "◆ " + (sess.starting_note || "Starting.") : live ? "◆ " + (sess.activity === "working" ? "Working" : sess.activity === "waiting" ? "Waiting on a permission prompt: open the terminal to answer it"
      : sess.activity === "idle" ? "Idle, waiting for you" : "Activity unknown") + " · last seen " + ago(sess.last_seen) : "◇ " + (endedWhy(sess) || "Not running");
    if (live && sess.prompt) { activity.textContent = ""; activity.appendChild(promptBlock(sid, sess.prompt, () => refresh(true), sess)); }
    pend.textContent = "";
    d.pending.forEach((p) => { const row = el("div", "prow"); row.appendChild(el("span", "", "Queued: “" + (p.text.length > 80 ? p.text.slice(0, 80) + "…" : p.text) + "”. " + (p.note || "")));
      row.appendChild(btn("Cancel", "tiny", async () => { await post("/api/messages/" + p.id + "/cancel"); refresh(true); })); pend.appendChild(row); });
    left.textContent = "";
    if (live && sess.managed === false) left.appendChild(btn("Move into Nightdesk", "", async () => { if (await adoptSession(sess)) refresh(true); }));
    else if (live) { left.appendChild(btn("Terminal", "", () => terminal(sess)));
      left.appendChild(btn(sess.standing ? "Break time" : "End", "danger", async () => { if (await endSession(sess)) refresh(true); })); }
    else left.appendChild(btn("Resume", "primary", async () => { await resumeSession(sid); refresh(true); }));
    const limits = (sess.limits && sess.limits.length) ? sess.limits : null;   // what its starting limits stop, in plain groups
    const limitText = limits ? "It was started with limits on: " + limits.join("; ") + ". " : "";
    const keepNote = (live ? "It keeps them while it runs: they go once it is ended and resumed. " : "") + "Nightdesk's other rules stay: no history rewrites and the usual force-push forms, a guest agent's own rules, and Grok's own deny list for a Grok session. They are a guard, not a sandbox: branch protection on GitHub is what really stops a force push.";
    const desk = btn(sess.standing ? "Remove its desk" : "Keep at a desk", "", async () => {
      if (!sess.standing && limits && !await confirmBox("Keep it at a desk? That lifts the limits it was started with. " + limitText + keepNote, "Keep at a desk")) return;
      try { const r = await post("/api/sessions/" + sid + "/standing", { on: !sess.standing });
        toast(sess.standing ? "No longer a desk. It will not be brought back after a reboot." : "Now a desk: it sits in the office and comes back after a reboot."
          + (r && r.limits === "next_start" ? " The limits it was started with go at its next start: end it, then resume it." :
             r && r.limits === "lifted" ? " The limits it was started with are lifted." : "")); await poll(); refresh(true); }
      catch (e) { toast(e.message, true); } });
    desk.title = "A desk sits in the office and is brought back, on the same conversation, when the machine restarts."; left.appendChild(desk);
    if (limits) {   // the limits its launch gave it (a night task's, a review's read-only list): only the owner lifts them, here
      const lift = btn("Lift its starting limits", "", async () => {
        if (!await confirmBox("Lift the limits this session was started with? " + limitText + keepNote, "Lift them")) return;
        try { const r = await post("/api/sessions/" + sid + "/lift-limits", {});
          toast(r && r.lifted ? (r.running ? "Lifted from its next start: it keeps them while it runs, so end it and resume it." : "Lifted.") : "It had no starting limits left.");
          refresh(true); }
        catch (e) { toast(e.message, true); } });
      lift.title = "Started with limits on: " + limits.join("; ") + ". Lifting them is yours to do."; left.appendChild(lift); }
    if (limits && !sess.standing) desk.title += " It would also lift the limits it was started with.";
    const ti = sess.tier_info || {};      // its model tier (#187): switched by ending and resuming once its turn is over
    const tierBtn = btn("Tier · " + (ti.tier || (ti.model ? "custom" : "default")) + (ti.pending ? " (pending)" : ""), "", () => {
      if (left.querySelector(".tpick")) return left.querySelector(".tpick").remove();
      const box = el("span", "tpick");
      ["default", "light", "normal", "hard", "premium"].forEach((t) => { const b = btn(t[0].toUpperCase() + t.slice(1), "tiny", async () => {
        try { const r = await post("/api/sessions/" + sid + "/tier", { tier: t });
          toast(r.applied === "now" ? "Moved to " + t + ": ended and resumed on the same conversation."
            : r.applied === "after this turn" ? "It moves to " + t + " once its turn is over (" + r.why + ")."
            : r.applied === "kept" ? r.why + "."
            : "It starts on " + t + " next time it is resumed."); box.remove(); refresh(true); }
        catch (e) { toast(e.message, true); } });
        b.title = t === "default" ? "No model or effort flag" : (ti.table && ti.table[t]) || ""; box.appendChild(b); });
      left.appendChild(box); });
    if (ti.failed) { tierBtn.classList.add("needs"); }
    tierBtn.title = (ti.failed ? ti.failed + " " : "") + "The model and effort tier: " + (ti.model ? [ti.model, ti.effort].filter(Boolean).join(" ") : "the agent's own default")
      + ". Switching ends and resumes it on the same conversation once its turn is over.";
    left.appendChild(tierBtn);
    const pl = btn("Plugins", "", () => pluginsWindow(sess)); pl.title = "Claude Code plugins for this session: suggested, installed, and the marketplaces' catalogs"; left.appendChild(pl);
    if (live) api("/api/plugins?sid=" + sid).then((d) => { const n = pendingSetups(d).length;   // installed but not set up here: say so on the button
      if (n) { pl.textContent = "Plugins · " + n + " to set up"; pl.classList.add("needs"); pl.title = n + " installed plugin" + (n > 1 ? "s are" : " is") + " not set up in this project yet. Open to set up."; } }).catch(() => {});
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
// A phone's finger scrolls the terminal (owner, iOS). xterm.js ignores touch while the program inside asks for mouse
// events (tmux with mouse on), so a drag did nothing. A one-finger vertical drag becomes the wheel events a mouse
// would send, which xterm hands to tmux in its own encoding (tmux scrolls its history). xterm sends one report per
// wheel event whatever its size, and tmux moves ROWS_PER_NOTCH lines per report, so the drag is added up and one
// line-mode notch goes per ROWS_PER_NOTCH rows of travel, the rest kept: the text follows the finger at any speed.
// Without mouse events xterm's own touch scrolling is left alone. A tap still reaches the terminal (keyboard).
const TOUCH_SLOP = 8, ROWS_PER_NOTCH = 5;
function touchScroll(holder, t) {
  let y = null, moved = false, travel = 0;
  const rowPx = () => { const scr = t.element && t.element.querySelector(".xterm-screen");
    return ((scr || holder).clientHeight / t.rows) || 17; };
  holder.addEventListener("touchstart", (e) => { y = e.touches.length === 1 ? e.touches[0].clientY : null; moved = false; travel = 0; },
    { passive: true, capture: true });
  holder.addEventListener("touchmove", (e) => {
    if (y === null || e.touches.length !== 1 || !t.element || t.modes.mouseTrackingMode === "none") return;
    const now = e.touches[0].clientY, dy = y - now;
    if (!moved && Math.abs(dy) < TOUCH_SLOP) return;
    moved = true; y = now; e.preventDefault(); e.stopPropagation();
    travel += dy; const notch = ROWS_PER_NOTCH * rowPx();
    while (Math.abs(travel) >= notch) {
      const dir = Math.sign(travel); travel -= dir * notch;
      t.element.dispatchEvent(new WheelEvent("wheel", { deltaY: dir, deltaMode: 1, clientX: e.touches[0].clientX,
        clientY: now, bubbles: true, cancelable: true }));
    }
  }, { passive: false, capture: true });
  const end = () => { y = null; };
  holder.addEventListener("touchend", end, { passive: true }); holder.addEventListener("touchcancel", end, { passive: true });
}
async function terminal(s) {
  const m = modal("Terminal", "term"); m.head.appendChild(el("span", "ititle", titleOf(s)));
  const note = el("span", "cmeta", "This is the session's real terminal. Closing this window leaves it running."); m.foot.appendChild(note);
  m.foot.appendChild(btn("Close", "", () => m.close()));
  const holder = el("div", "termbox"); m.body.appendChild(holder);
  try { await loadXterm(); } catch (e) { holder.textContent = e.message; return; }
  const css = getComputedStyle(document.documentElement);
  const t = new Terminal({ fontFamily: css.getPropertyValue("--mono"), fontSize: innerWidth < 820 ? 11 : 13, cursorBlink: true, scrollback: 5000,
    theme: { background: "#000000", foreground: css.getPropertyValue("--term-ink").trim(), cursor: css.getPropertyValue("--accent").trim() } });
  const fit = new FitAddon.FitAddon(); t.loadAddon(fit); t.open(holder); fit.fit(); touchScroll(holder, t);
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
async function newSession(folder) {
  let o; try { o = await api("/api/options?ws=" + wsVal()); } catch (e) { return toast(e.message, true); }
  const ag = o.agents[0];   // Claude Code's options; the agent picked first is config.toml's default provider (nd tiers)
  const first = (o.tiers && o.agents.some((a) => a.name === o.tiers.provider)) ? o.tiers.provider : ag.name;
  const pick = { agent: first, agent_name: "", model: "", effort: "", tier: "", cwd: folder || (o.folders[0] && o.folders[0].cwd) || o.roots[0] || "" };
  const m = modal("New session", "narrow");
  const wsNow = typeof state.ws === "number" ? wsById(state.ws) : null;
  if (wsNow) m.head.appendChild(wsTag(wsNow.id, "Launched in " + wsNow.name + ". A folder not yet filed is filed there."));
  const field = (label, node) => { m.body.appendChild(el("div", "label flabel", label)); m.body.appendChild(node); return node; };
  const chips = (key, options, onpick) => { const row = el("div", "picker");
    options.forEach(([value, label, title]) => { const c = el("button", "pchip", label); if (title) c.title = title;
      c.setAttribute("aria-pressed", String(pick[key] === value));
      c.addEventListener("click", () => { pick[key] = value; row.querySelectorAll(".pchip").forEach((x) => x.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); if (onpick) onpick(value); });
      row.appendChild(c); });
    return row; };
  // A second agent (Grok Build): no Claude options; it works in its own worktree, only where the project allows it.
  const copts = el("div", "copts"), gnote = el("div", "cmeta pwarn"); gnote.hidden = true;
  const agentPicked = (v) => { const a = o.agents.find((x) => x.name === v) || ag; const second = !!a.second;
    copts.hidden = second; gnote.hidden = !second; if (second) { pick.agent_name = ""; pick.model = ""; pick.effort = ""; }
    m.foot.querySelectorAll(".tpick").forEach((x) => x.remove());   // open Timer choices: they would start Claude Code
    m.foot.querySelectorAll(".claudeonly").forEach((b) => { b.hidden = second; });
    gnote.textContent = second ? a.display + " works on a new branch in its own git worktree beside the project, and only in a project whose card allows it. "
      + "The project's code, and anything it reads there, goes to " + (a.vendor || "its maker") + ". It runs on your plan's usage, or within the weekly cap if you pay per use (Admin, Agents)."
      + (a.installed === false ? " It is not installed on this machine yet." : "") : ""; };
  const agentChips = field("Agent", chips("agent", o.agents.map((a) => [a.name, a.second ? a.display : "#" + a.name, a.installed === false ? "Not installed on this machine" : ""]), agentPicked));
  m.body.appendChild(gnote);
  // A tier names a model and effort from config.toml's table for the agent picked (nd tiers); "Default" adds no flag.
  const tierLine = (t) => { const tb = (o.tiers && o.tiers.tables[pick.agent]) || {}; return tb[t] || ""; };
  const trow = field("Tier", chips("tier", [["", "Auto", "The project's tier from its card, else the one Admin, Models gives sessions you start; a model or effort picked below is used on its own instead"], ["default", "Default", "No model or effort flag (the agent's own choice), unless one is picked below"]]
    .concat(["light", "normal", "hard", "premium"].map((t) => [t, t[0].toUpperCase() + t.slice(1), tierLine(t)]))));
  trow.title = "Light to Premium: a model or effort picked below replaces only that half of the tier. On Auto or Default, a model or effort picked below is used on its own";
  // Default says what the agent itself starts on with no flag (tiers.default_shown), never a guess
  const dflt = () => ((o.agents.find((x) => x.name === pick.agent) || {}).default || {});
  const tierTitles = () => trow.querySelectorAll(".pchip").forEach((c, i) => { if (i >= 2) c.title = tierLine(["light", "normal", "hard", "premium"][i - 2]);
    if (i === 1) { const d = dflt(); c.textContent = d.label ? "Default · " + d.label : "Default"; c.title = "No model or effort flag, unless one is picked below. " + (d.title || ""); } });
  tierTitles();
  agentChips.addEventListener("click", tierTitles);   // each agent has its own table
  if (o.tiers_error) m.body.appendChild(el("div", "cmeta pwarn", o.tiers_error));
  (o.tiers_problems || []).forEach((p) => m.body.appendChild(el("div", "cmeta pwarn", "Claude Code would refuse " + p)));
  m.body.appendChild(copts);
  const cfield = (label, node) => { copts.appendChild(el("div", "label flabel", label)); copts.appendChild(node); return node; };
  if (ag.named_agents.length) cfield("Named agent", chips("agent_name", [["", "None"]].concat(ag.named_agents.map((n) => [n, n]))));
  // "Default" adds no flag: the session gets whatever Claude Code would give it.
  const main = ag.models.filter((x) => x.main), rest = ag.models.filter((x) => !x.main);
  const mrow = cfield("Model", chips("model", [["", "Default"]].concat(main.map((x) => [x.id, x.label]))));
  if (rest.length) { const more = el("button", "pchip ghost", "More"); more.addEventListener("click", () => { more.remove();
      rest.forEach((x) => { const c = el("button", "pchip", x.label); c.setAttribute("aria-pressed", "false");
        c.addEventListener("click", () => { pick.model = x.id; mrow.querySelectorAll(".pchip").forEach((y) => y.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); }); mrow.appendChild(c); }); });
    mrow.appendChild(more); }
  if (!ag.models.length) mrow.appendChild(el("span", "cmeta", "Claude Code's model list could not be read."));
  cfield("Effort", chips("effort", [["", "Default"]].concat(ag.efforts.map((e) => [e, e]))));
  const path = el("input", "finput"); path.value = pick.cwd; path.spellcheck = false;
  const frow = field("Folder", el("div", "picker"));
  o.folders.slice(0, 14).forEach((f) => { const c = el("button", "pchip", f.project); c.title = f.cwd; c.setAttribute("aria-pressed", String(f.cwd === pick.cwd));
    c.addEventListener("click", () => { path.value = f.cwd; frow.querySelectorAll(".pchip").forEach((x) => x.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); if (!name.value) name.placeholder = f.project; });
    frow.appendChild(c); });
  m.body.appendChild(path);
  const name = field("Name", el("input", "finput")); name.placeholder = "a short session name"; name.maxLength = 80;
  const pc = composer("what the session should do first (leave empty to open it and wait)"); field("Prompt", pc.wrap); m.onclose = () => pc.clear();
  const left = el("div", "fleft"); m.foot.appendChild(left);
  const timer = btn("Timer", "", () => { if (left.querySelector(".tpick")) return left.querySelector(".tpick").remove();
    const box = el("span", "tpick"); [["30 min", 30], ["1 h", 60], ["2 h", 120], ["4 h", 240]].forEach(([t, mins]) => box.appendChild(btn(t, "tiny", async () => {
      const b = body(); if (pc.busy()) return toast("An attachment is still uploading.");
      try { await post("/api/jobs", { kind: "launch", name: b.name || "Timed session", target: b.cwd, text: b.prompt, model: b.model, effort: b.effort, tier: b.tier, sched: "once", in_minutes: mins });
        m.close(); toast("It starts in " + t + ". It waits at the top of Up next."); goTab("sprint"); } catch (e) { toast(e.message, true); } })));
    left.appendChild(box); });
  timer.title = "Start this session later"; timer.classList.add("claudeonly"); left.appendChild(timer);
  // Launch, Queue and Timer all send what was picked: the tier ("" is Auto: the project's or the role's at the start)
  const body = () => ({ agent: pick.agent, agent_name: pick.agent_name, model: pick.model, effort: pick.effort, tier: pick.tier, cwd: path.value.trim(), name: name.value.trim(), prompt: pc.text(), workspace_id: typeof state.ws === "number" ? state.ws : null });
  const go = async (pathname, done) => { if (pc.busy()) return toast("An attachment is still uploading."); try { await post(pathname, body()); m.close(); toast(done); await load(); await poll(); } catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  m.foot.appendChild(btn("Cancel", "", () => m.close()));
  const queue = btn("Queue", "claudeonly", () => go("/api/plans", "Queued under Up next.")); queue.title = "Put it under Up next on Now, to start later";
  m.foot.appendChild(queue);
  m.foot.appendChild(btn("Launch", "primary", () => go("/api/launch", "Launching. It appears as live in a few seconds.")));
  if (pick.agent !== ag.name) agentPicked(pick.agent);   // after the footer: Timer and Queue are Claude Code's only
  name.focus();
}

// ---- Projects ------------------------------------------------------------
async function loadProjects() {
  const r = await api("/api/projects?ws=" + wsVal()); const key = state.psort || "recent";
  const sorted = r.projects.slice().sort(key === "name" ? (a, b) => a.project.localeCompare(b.project)
    : key === "sessions" ? (a, b) => b.sessions - a.sessions : (a, b) => (b.last_worked || b.started || "").localeCompare(a.last_worked || a.started || ""));
  const main = $("content"); main.textContent = "";
  const head = el("div", "heading"); const l = el("span", "label", "Projects"); l.appendChild(el("span", "n", String(sorted.length))); head.appendChild(l);
  const sorts = el("div", "sorts");
  [["name", "A–Z"], ["sessions", "Sessions"], ["recent", "Recent"]].forEach(([k, label]) => { const b = el("button", "", label);
    b.setAttribute("aria-pressed", String(k === key)); b.addEventListener("click", () => { state.psort = k; load(); }); sorts.appendChild(b); });
  head.appendChild(sorts); const np = btn("New project", "primary right", () => newProject(r.projects)); head.appendChild(np); main.appendChild(head);
  const tile = (p) => {
    const t = el("div", "ptile" + (p.live ? " lit" : "")); t.dataset.search = (p.project + " " + p.cwd).toLowerCase(); t.tabIndex = 0;
    draggable(t, "project", p.cwd, p.project);
    if (p.workspace_id && wsById(p.workspace_id)) t.style.setProperty("--ws", wsById(p.workspace_id).colour);
    const top = el("div", "ptop"); top.appendChild(el("div", "pname", p.project));
    const copy = btn("Path", "tiny", async (e) => { e.stopPropagation(); try { await navigator.clipboard.writeText(p.cwd); toast("Path copied."); } catch (_) { toast(p.cwd); } }); copy.title = p.cwd;
    const start = btn("+", "tiny primary", (e) => { e.stopPropagation(); newSession(p.cwd); }); start.title = "New session in this folder";
    if (!p.exists) { start.disabled = true; start.title = "This folder no longer exists."; }
    const cardB = btn("Card", "tiny", (e) => { e.stopPropagation(); projectCard(p.cwd); }); cardB.title = "Your note, this project's settings, and what Nightdesk reads from its folder";
    top.appendChild(cardB); top.appendChild(copy); top.appendChild(start); t.appendChild(top);
    const row = (k, v) => { const d = el("div", "prow2"); d.appendChild(el("span", "k", k)); d.appendChild(el("span", "", v)); t.appendChild(d); };
    row("Started", stamp(p.started)); row("Last worked", p.last_worked ? stamp(p.last_worked) : "not yet");
    const foot = el("div", "pfoot");
    foot.appendChild(el("span", "pcount", p.sessions + (p.sessions === 1 ? " session" : " sessions") + (p.live ? " · " + p.live + " live" : "") + (p.exists ? "" : " · folder gone")));
    const mv = el("button", "wsbtn"); mv.appendChild(wsTag(p.workspace_id)); mv.title = "Move this project to another workspace";
    mv.addEventListener("click", async (e) => { e.stopPropagation();
      const to = await pickWorkspace("Move " + p.project + " to", p.workspace_id, false); if (to === undefined || to === p.workspace_id) return;
      try { await post("/api/projects/move", { cwd: p.cwd, workspace_id: to }); toast(p.project + " moved to " + wsLabel(to) + ". Its sessions follow."); await poll(); load(); }
      catch (err) { toast(err.message, true); } });
    foot.appendChild(mv); t.appendChild(foot);
    const open = () => goTab("sessions", p.cwd);
    t.addEventListener("click", open); t.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
    return t;
  };
  // With every workspace shown, group the tiles by workspace, in the owner's order.
  const groups = state.ws !== null ? [[null, sorted]] : state.workspaces.map((w) => [w, sorted.filter((p) => p.workspace_id === w.id)])
    .concat([[{ id: null, name: "Unassigned", colour: "#5a5852" }, sorted.filter((p) => !p.workspace_id || !wsById(p.workspace_id))]]);
  groups.forEach(([w, list]) => {
    if (!list.length && !w) return;
    if (w) { const h = el("div", "wshead"); const d = el("i", "wsdot"); d.style.background = w.colour; h.appendChild(d); h.appendChild(el("span", "", w.name)); h.appendChild(el("span", "n", String(list.length))); main.appendChild(h); }
    const grid = el("div", "pgrid"); list.forEach((p) => grid.appendChild(tile(p)));
    if (w) { const sect = el("div", "wsgroup"); sect.appendChild(main.lastChild); sect.appendChild(grid);
      if (!list.length) grid.appendChild(el("div", "dropnote", "No projects here yet. Drag one in."));
      dropTarget(sect, w.id, ["project"]); main.appendChild(sect); }
    else main.appendChild(grid);
  });
  if (!sorted.length) main.appendChild(el("div", "empty", state.ws === null ? "No projects yet. A project appears when a session runs in its folder, or with New project."
    : "No projects in " + wsLabel(state.ws) + " yet. Use New project, or move one here from All."));
  filterCards();
}
// A project's card: the owner's note (saved here only) and what Nightdesk reads from the folder.
const CARD_NOTE_MAX = 2000;
// Three parts (owner: "the card still says Save note, but we're saving more than just the note"): the note, the one
// thing that waits for its own Save; Settings, each saved the moment it is picked; and what Nightdesk reads from the
// folder. Closing with an unsaved note asks, never saves it unasked: a suggestion in the box is not the owner's yet.
function cardSection(body, title, hint, cls) {
  const sec = el("section", "pcsec" + (cls ? " " + cls : "")); const h = el("div", "pchead"); h.appendChild(el("span", "ctitle", title));
  if (hint) h.appendChild(el("span", "chint", hint)); sec.appendChild(h); body.appendChild(sec); return sec;
}
// The question a card asks before it closes on an unsaved note: "keep" (Escape, the backdrop), "discard" or "save".
function unsavedNote(project) {
  return new Promise((resolve) => {
    const q = modal("Unsaved note", "small"); let answer = "keep";
    q.body.appendChild(el("p", "ctext", "Your note for " + project + " has changes that are not saved."));
    q.onclose = () => resolve(answer);
    const keep = btn("Keep editing", "", () => q.close());
    q.foot.append(keep, btn("Discard changes", "danger", () => { answer = "discard"; q.close(); }),
      btn("Save note", "primary", () => { answer = "save"; q.close(); }));
    keep.focus();
  });
}
async function projectCard(cwd) {
  let c; try { c = (await api("/api/projects/card?cwd=" + encodeURIComponent(cwd))).card; } catch (e) { toast(e.message, true); return; }
  const m = modal(c.project, "narrow");
  const where = el("div", "cpath"); where.appendChild(el("span", "cmeta", c.cwd + (c.exists ? "" : " (folder gone)")));
  where.appendChild(btn("Copy path", "tiny", async () => { try { await navigator.clipboard.writeText(c.cwd); toast("Path copied."); } catch (_) { toast(c.cwd); } }));
  m.body.appendChild(where);

  // ---- the note
  const ns = cardSection(m.body, "Your note", "handed to each new session here, and read by the chief");
  const note = el("textarea", "finput pnote"); note.rows = 5; note.maxLength = CARD_NOTE_MAX; note.value = c.note || "";
  note.placeholder = "What this project is for, who it is for, anything a new session should know.";
  let saved = c.note || "";
  const sg = c.suggested;
  let pending = !!sg;                  // a session's suggestion waits until a save (Reviewer #219: Save note drops it)
  if (sg && !c.note) { note.value = sg.text;
    ns.appendChild(el("div", "cmeta psugnote", "Suggested by " + (sg.by || "a session") + ". It is not your note until you press Save note: edit it first if you like."));
  }
  const start = note.value;            // what the box opened with: an untouched suggestion is not a change of yours
  ns.appendChild(note);
  const nrow = el("div", "nrow"); const nstate = el("span", "cmeta");
  // a suggestion still as it came, with no note of the owner's saved: not theirs, so closing never asks about it
  const untouched = () => !!(sg && !c.note && saved === "" && note.value === start);
  const saveNote = async (text) => {
    // Reviewer #219: what is typed while the save is on its way is kept (the box changes only if it still holds what was
    // sent), and `saved` is what the server stored (it trims), so the state line never claims more than is kept
    try { const r = await post("/api/projects/card", { cwd: c.cwd, note: text }); const stored = typeof r.note === "string" ? r.note : text;
      saved = stored; pending = false; if (note.value === text) note.value = stored; toast(stored.trim() ? "Note saved." : "Note cleared."); sync(); return true; }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); return false; } };
  const sb = btn("Save note", "tiny primary", () => saveNote(note.value));
  const sync = () => { const d = note.value !== saved; sb.disabled = !d && !pending;
    nstate.textContent = d ? (untouched() ? "A suggestion: not your note until you save it." : "Not saved yet.")
      : pending ? "A suggestion is waiting: Save note keeps the box as it is and drops it." : saved.trim() ? "Saved." : "No note yet."; };
  note.addEventListener("input", sync);
  nrow.append(sb, nstate); ns.appendChild(nrow); sync();
  if (sg && c.note) {
    const box = el("div", "psuggest"); box.appendChild(el("div", "label flabel", "Suggested change, from " + (sg.by || "a session")));
    box.appendChild(el("div", "pabout", sg.text));
    box.appendChild(btn("Use this suggestion", "tiny", () => { note.value = sg.text; note.focus(); sync(); }));
    box.appendChild(el("div", "cmeta", "Save note keeps whatever is in the box and drops the suggestion."));
    ns.appendChild(box);
  }

  // ---- settings: each one saves the moment it is picked
  const ss = cardSection(m.body, "Settings", "each change saves as soon as you pick it");
  projectTier(ss, c);
  projectAgents(ss, c);
  projectUpkeep(ss, c);

  // ---- what Nightdesk reads from the folder
  const rs = cardSection(m.body, "From the folder", "read from disk each time the card opens; change these in the project itself");
  const g = c.git;
  if (g) { rs.appendChild(el("div", "label flabel", "Git"));
    rs.appendChild(el("div", "pabout", [g.branch && "on " + g.branch, g.last_tag ? "last tag " + g.last_tag : "no tags",
      g.working && g.release && "flow " + g.working + " → " + g.release, g.unreleased ? g.unreleased + " unreleased" + (g.unreleased_code === 0 ? ", docs only" : g.unreleased_docs ? " (" + g.unreleased_code + " code, " + g.unreleased_docs + " docs)" : "") : null,
      g.register && "decision register #" + g.register].filter(Boolean).join(" · "))); }
  projectChecks(rs, c);
  const texts = (c.about || []).map((a) => ["From " + a.from, a.text]).concat((c.docs || []).filter((d) => d.path && d.text).map((d) => ["From " + d.path, d.text]));
  if (texts.length) { const d = el("details", "cread"); d.appendChild(el("summary", "", "What its files say · " + texts.map(([t]) => t.slice(5)).join(", ")));
    texts.forEach(([t, x]) => { d.appendChild(el("div", "label flabel", t)); d.appendChild(el("div", "pabout", x)); }); rs.appendChild(d); }
  else rs.appendChild(el("div", "cmeta", "No README.md or CLAUDE.md yet, so your note is all that says what this project is."));
  if ((c.files || []).length) { rs.appendChild(el("div", "label flabel", "Shared by its sessions · " + c.files.length));
    rs.appendChild(filesList(c.files, true)); }

  const done = btn("Done", "primary", () => m.close()); m.foot.appendChild(done);
  // closing with an unsaved note: the card stays open while it asks (Reviewer #219: a question after the card was gone
  // lost the note on Escape or a failed save). Keep editing is the default and what Escape means; Save note closes
  // only once the save went through; Discard changes closes without it
  let asking = false;
  m.guard = () => {
    // nothing of the owner's to keep: the saved note unchanged (a suggestion they edited, even to empty, still asks)
    if ((note.value === saved && !(pending && note.value !== start)) || untouched()) return true;
    // one question at a time, held until its save has ended; a save closes only if nothing was typed meanwhile
    if (!asking) { asking = true; unsavedNote(c.project).then(async (a) => {
      try { if (a === "save") { if (await saveNote(note.value) && note.value === saved) m.close(true); else note.focus(); }
        else if (a === "discard") m.close(true);
        else note.focus(); } finally { asking = false; } }); }
    return false; };
  note.focus();
}
// What the project has for checking its own work (docs/UPKEEP.md sections 1 and 4): its verify skills, its PRODUCT,
// DESIGN and SECURITY documents, and whether SECURITY.md has a threat model. Presence only; the documents' own
// words are shown with the README's (projectCard).
function projectChecks(body, c) {
  if (!c.exists || !c.docs) return;
  body.appendChild(el("div", "label flabel", "Checks"));
  const v = c.verify || [];
  body.appendChild(el("div", "pabout", v.length ? "Verify skill: " + v.join(", ")
    : "No verify skill (.claude/skills/verify/SKILL.md): nothing tells a session how to check its work end to end."));
  const lv = c.last_verify;
  if (lv) body.appendChild(el("div", "pabout", "Last verify run: " + (lv.result === "pass" ? "passed" : "FAILED") + " on " + lv.sha.slice(0, 9)
    + ", " + lv.at.slice(0, 16).replace("T", " ") + (lv.agent ? ", by " + lv.agent : "") + "."));
  const miss = (c.docs || []).filter((d) => !d.path).map((d) => d.name + ".md");
  if (miss.length) body.appendChild(el("div", "pabout", "Missing: " + miss.join(", ") + " (in docs/ or at the top)."));
  if (c.threat_model !== true) body.appendChild(el("div", "pabout pflag", c.threat_model === null
    ? "No threat model: there is no SECURITY.md." : "No threat model: SECURITY.md has no section on threats or what it does not protect against."));
}
// Weekly upkeep (docs/UPKEEP.md section 2): routines you tick here run as night tasks on the chosen day, within the
// night budget. Nothing is ticked by default; each box and the day save at once (upkeep.save, from this page only).
const UPKEEP_DAYS = [["mon", "Monday night"], ["tue", "Tuesday night"], ["wed", "Wednesday night"], ["thu", "Thursday night"], ["fri", "Friday night"], ["sat", "Saturday night"], ["sun", "Sunday night"]];
function projectUpkeep(body, c) {
  const u = c.upkeep; if (!c.exists || !u || !(u.choices || []).length) return;
  body.appendChild(el("div", "label flabel", "Weekly upkeep"));
  body.appendChild(el("div", "cmeta", "Ticked jobs run overnight on a branch, within the night budget, and end as a Done line or a branch for this project's session to turn into a pull request. Night workers never push, merge or deploy."));
  let chosen = new Set(u.chosen || []), day = u.day || "sun";
  const save = async (undo) => {
    try { const r = await post("/api/projects/upkeep", { cwd: c.cwd, routines: [...chosen], day });
      chosen = new Set(r.routines || []); day = r.day; toast(chosen.size ? "Weekly upkeep saved." : "No weekly upkeep for " + c.project + "."); }
    catch (e) { undo(); if (e.message !== "signed out") toast(e.message, true); } };
  (u.choices || []).forEach((r) => {
    const row = el("label", "pagent"); const box = el("input"); box.type = "checkbox"; box.checked = chosen.has(r.id);
    row.appendChild(box); row.appendChild(el("span", "", r.label + (r.ends === "branch" ? " (a draft for the project's session to check)" : "")));
    body.appendChild(row);
    box.addEventListener("change", () => { if (box.checked) chosen.add(r.id); else chosen.delete(r.id);
      save(() => { box.checked = !box.checked; if (box.checked) chosen.add(r.id); else chosen.delete(r.id); }); });
  });
  const drow = el("label", "pagent"); drow.appendChild(el("span", "", "Runs on"));
  const sel = el("select", "finput short"); UPKEEP_DAYS.forEach(([v, t]) => { const o = el("option", "", t); o.value = v; sel.appendChild(o); });
  sel.value = day; drow.appendChild(sel); body.appendChild(drow);
  sel.addEventListener("change", () => { const was = day; day = sel.value; save(() => { day = was; sel.value = was; }); });
}
// The tier new sessions here start on (#187; tiers.py): its sessions, workers and night tasks, unless one is picked
// when starting. "Its roles" goes back to Admin, Models. Saved at once on the folder's own project (never a parent's,
// so a sibling never changes); the page is its only writer, and redraws from what the save says is now in force.
const baseName = (p) => String(p || "").replace(/\/+$/, "").replace(/^.*\//, "");
// A model of the owner's own instead of a tier (tiers.parse_custom): "agent:model effort". `am` is each agent's
// models and effort levels (agent_models); `cur` the saved one ({provider, model, effort}) or null. `opts.start`: the
// agent it opens on when nothing is saved (a project's primary, a role's agent); `opts.only`: the one agent it offers
// (the second reviewer's: its chips choose the agent, the picker only its model). box.choice() gives the text to
// save, "" while no model is typed.
const ownOf = (v) => { const m = /^([^:\s]+):(\S+)(?:\s+(\S+))?$/.exec(v || ""); return m ? { provider: m[1], model: m[2], effort: m[3] || null } : null; };
const ownWords = (v) => { const m = /^([^:\s]+):(\S+)(?:\s+(\S+))?$/.exec(v || ""); return m ? m[2] + (m[3] ? " " + m[3] : "") + " (" + m[1] + ")" : v; };
// A model and an effort, from dropdowns only (owner: "make it fool proof"): the agent's own list, each model by its name
// and id, and only the efforts that model takes (am.per_model, Grok) or the agent's levels (Claude Code). A saved value
// the list no longer has stays offered, marked, so a redraw never drops it. Typing is offered only when the agent's
// list cannot be read, and says so.
const modelLabel = (a, id) => { const l = ((a || {}).labels || {})[id]; return l && l !== id ? l + " · " + id : id; };
function modelField(a, cur, agentName) {
  const ms = (a && a.models) || [];
  if (!ms.length) { const mi = el("input", "finput short"); mi.placeholder = "model id"; mi.spellcheck = false; mi.value = cur || "";
    mi.title = agentName + "'s model list could not be read here: type a model id it knows"; mi.style.width = "14em"; return mi; }
  const sel = el("select", "finput short"); const add = (v, t) => { const o = el("option", "", t); o.value = v; sel.appendChild(o); };
  add("", "Pick a model…"); ms.forEach((id) => add(id, modelLabel(a, id)));
  if (cur && !ms.includes(cur)) add(cur, cur + " (not listed now)");
  sel.value = cur || ""; sel.style.width = "auto"; sel.style.maxWidth = "100%"; return sel;
}
function effortField(a, model, cur) {
  const es = el("select", "finput short"); es.style.width = "auto"; es.style.maxWidth = "100%";   // its words show whole
  const fill = (m, keep) => { const per = a && a.per_model && m && a.per_model[m]; const levels = per || (a && a.efforts) || [];
    const dflt = a && a.default_effort && m && a.default_effort[m];
    const opts = [["", dflt ? "Its default effort (" + dflt + ")" : "Its default effort"]].concat(levels.map((e) => [e, e + " effort"]));
    if (keep && !levels.includes(keep)) opts.push([keep, keep + " (not listed for this model)"]);
    es.replaceChildren(...opts.map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
    es.value = keep && opts.some(([v]) => v === keep) ? keep : ""; es.hidden = !levels.length && !keep; };
  // a new model keeps the effort only when that model takes it
  es.refill = (m) => { const per = a && a.per_model && a.per_model[m]; fill(m, per && !per.includes(es.value) ? "" : es.value); };
  fill(model, cur || ""); return es;
}
function modelPick(am, cur, onchange, opts) {
  opts = opts || {}; const box = el("span", "picker mpick");
  const names = opts.only ? [opts.only] : Object.keys(am || {});
  if (opts.only && cur && cur.provider !== opts.only) cur = null;      // another agent's model is not this one's
  const ag = el("select", "finput short"); names.forEach((n) => { const o = el("option", "", n); o.value = n; ag.appendChild(o); });
  ag.value = (cur && cur.provider) || (names.includes(opts.start) ? opts.start : names[0]) || "";
  ag.disabled = !!opts.only;
  ag.title = opts.only ? "The second reviewer's agent: change it with its own chips" : "Which agent this model is for: other agents keep their own";
  let mi, es;
  const ch = () => onchange && onchange(box.choice());
  const fill = (m0, e0) => { const a = (am || {})[ag.value];
    mi = modelField(a, m0, ag.value); es = effortField(a, m0, e0);
    mi.addEventListener(mi.tagName === "SELECT" ? "change" : "input", () => { es.refill(mi.value.trim()); ch(); });
    es.addEventListener("change", ch);
    box.replaceChildren(ag, mi, es); };
  box.choice = () => mi.value.trim() ? ag.value + ":" + mi.value.trim() + (es.value ? " " + es.value : "") : "";
  ag.addEventListener("change", () => { fill("", ""); ch(); });
  fill((cur && cur.model) || "", (cur && cur.effort) || "");
  return box;
}
function projectTier(body, c) {
  const box = el("div"); body.appendChild(box);
  const TIERL = [["", "Admin's choice"], ["default", "Default"], ["light", "Light"], ["normal", "Normal"], ["hard", "Hard"], ["premium", "Premium"]];

  const label = (v) => (TIERL.find(([x]) => x === (v || "")) || [, ownWords(v)])[1];
  let agentModels = null;              // read once, when Model… first opens
  const save = async (v) => {
    try { const r = await post("/api/projects/tier", { cwd: c.cwd, tier: v || null });
      Object.assign(c, { tier: r.tier, tier_own: r.tier_own, tier_project: r.tier_project, tier_from: r.tier_from });
      draw();
      toast(r.tier_own ? "New sessions in " + baseName(r.cwd) + " start on " + label(r.tier_own) + "."
        : r.tier_from ? baseName(r.cwd) + " has no tier of its own now: it uses " + baseName(r.tier_from) + "'s, " + label(r.tier) + "."
        : baseName(r.cwd) + " follows the roles' tiers again."); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  const draw = () => {
    box.replaceChildren();
    box.appendChild(el("div", "label flabel", "Model for new sessions here"));
    // one line per choice, in the order of the chips (owner: "I'm just confused on what all to select here")
    const help = el("ul", "cmeta tierhelp");
    [["Admin's choice", "each kind of work uses the tier set for it in Admin, Models. Pick this if unsure."],
     ["Default", "no setting: the agent starts on its own default (shown on the chip)."],
     ["Light to Premium", "one tier for everything started here: cheap and quick up to the strongest. Hover a chip to see its model."],
     ["Exact model…", "one model and effort, for one agent; the project's other agents keep their tiers."]]
      .forEach(([k, t]) => { const li = el("li"); li.append(el("b", "", k + ": "), t); help.appendChild(li); });
    box.appendChild(help);
    box.appendChild(el("div", "cmeta", "For sessions started from now on; a running chat keeps its own (its Tier button switches it)."));
    if (c.tier_project) box.appendChild(el("div", "cmeta", "This folder is part of the " + baseName(c.tier_project) + " project: a tier picked here applies to the whole project."));
    if (c.tier_from) box.appendChild(el("div", "cmeta", "No tier is set on this project, so it uses " + baseName(c.tier_from) + "'s: " + label(c.tier) + ". Picking one here sets its own; " + baseName(c.tier_from) + " and the projects beside it do not change."));
    const row = el("div", "picker"); const own = !!(c.tier_own && c.tier_own.includes(":")); const now = own ? "custom" : (c.tier_own || "");
    TIERL.forEach(([v, t]) => {
      const b = el("button", "pchip", v === "" && c.tier_from ? "From " + baseName(c.tier_from) : t); b.setAttribute("aria-pressed", String(now === v));
      const x = c.tier_default || {};   // what Default starts this project's agent on, its own settings read (tiers.default_shown)
      if (v === "default" && x.label) b.textContent = "Default · " + x.label;
      const line = (c.tier_lines || {})[v];     // what this tier runs each agent on (config.toml's tables, Admin)
      b.title = v === "" ? (c.tier_from ? "Nothing set on this project: it uses " + baseName(c.tier_from) + "'s tier" : "The tier each role has in Admin, Models") : v === "default" ? "No model or effort flag: the agent's own choice" : (line || "");
      if (v === "default" && x.title) b.title += ". " + x.title;
      b.addEventListener("click", () => save(v));
      row.appendChild(b); });
    // a model of its own: picked, then Use (a half-typed model is never saved). The agents' model and effort lists
    // are read only when it opens (Claude Code's effort levels come from `claude --help`): the card opens at once
    const pk = el("span", "picker"); pk.hidden = true;
    const open = async () => {
      if (!agentModels) { try { agentModels = await api("/api/models/agents"); } catch (e) { if (e.message !== "signed out") toast(e.message, true); return; } }
      if (!pk.firstChild) {
        const mp = modelPick(agentModels, ownOf(c.tier_own), null, { start: c.primary || "claude" });   // its sessions' agent
        pk.append(mp, btn("Use", "tiny", () => { const v = mp.choice(); if (!v) return toast("Pick a model first.", true); save(v); })); }
      pk.hidden = false; };
    const mb = el("button", "pchip", own ? "Model · " + label(c.tier_own) : "Exact model…"); mb.setAttribute("aria-pressed", String(own));
    mb.title = "A model and effort of this project's own, instead of a tier";
    mb.addEventListener("click", () => { if (pk.hidden) open(); else pk.hidden = true; });
    row.appendChild(mb); box.appendChild(row); box.appendChild(pk);
    if (own) open();
  };
  draw();
}
// Agents allowed in a project besides Claude Code (owner, item 527; allow.py). Off by default; each box saves at once,
// and its warning always shows: the project's code goes to that agent's maker. Nothing is excluded by name.
function projectAgents(body, c) {
  const choices = c.agent_choices || [];
  if (!choices.length) return;
  body.appendChild(el("div", "label flabel", "Agents allowed here"));
  body.appendChild(el("div", "cmeta", "Claude Code always works here. Another agent works here only if you tick it."));
  let on = new Set((c.agents || []).filter((a) => a !== "claude"));
  choices.forEach((a) => {
    const row = el("label", "pagent"); const box = el("input"); box.type = "checkbox"; box.checked = on.has(a.id);
    row.appendChild(box); row.appendChild(el("span", "", "Allow " + a.display)); body.appendChild(row);
    body.appendChild(el("div", "cmeta pwarn", "Allowing it sends this project's code, and anything its sessions read in this folder, to "
      + (a.vendor || "its maker") + "." + (a.ready ? "" : " Nightdesk does not start " + a.display + " sessions yet; this records your choice for when it does.")));
    box.addEventListener("change", async () => {
      const next = new Set(on); if (box.checked) next.add(a.id); else next.delete(a.id);
      try { const r = await post("/api/projects/agents", { cwd: c.cwd, agents: [...next] }); on = new Set((r.agents || []).filter((x) => x !== "claude"));
        toast(box.checked ? a.display + " allowed in " + c.project + "." : a.display + " is no longer allowed in " + c.project + "."); }
      catch (e) { box.checked = !box.checked; if (e.message !== "signed out") toast(e.message, true); }
    });
  });
  // The primary agent works in the main checkout; every other agent is a guest in its own worktree (item 549).
  body.appendChild(el("div", "label flabel", "Main agent"));
  body.appendChild(el("div", "cmeta", "Works in the project's own folder. Any other agent is a guest: it works on a branch in its own copy of the folder and hands back a report. Guests cannot merge, reset or rewrite history, change remotes or restart services."));
  const prow = el("div", "picker"); body.appendChild(prow);
  const drawPrimary = (cur, allowedNow) => { prow.textContent = "";
    [{ id: "claude", display: "Claude Code" }].concat(choices).forEach((a) => {
      const b = el("button", "pchip", a.display); b.setAttribute("aria-pressed", String(cur === a.id));
      const ok = a.id === "claude" || allowedNow.includes(a.id);
      b.disabled = !ok; if (!ok) b.title = "Allow " + a.display + " above first.";
      b.addEventListener("click", async () => { try { const r = await post("/api/projects/agents", { cwd: c_cwd, primary: a.id });
        drawPrimary(r.primary, r.agents || []); toast(a.display + " is the primary agent in " + c.project + "."); }
        catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
      prow.appendChild(b); }); };
  const c_cwd = c.cwd;
  drawPrimary(c.primary || "claude", c.agents || []);
  // Who reviews its pull requests (rule 9, owner item 765; allow.reviewer): by default an agent other than the one
  // that wrote it. nd checks says when the choice cannot be met (not allowed, or the author itself).
  body.appendChild(el("div", "label flabel", "Who reviews its pull requests"));
  body.appendChild(el("div", "cmeta", "The other agent (the default): Claude Code's work is reviewed by Grok, and Grok's by Claude Code. Or always one agent. Only an agent allowed here can review."));
  const rrow = el("div", "picker"); body.appendChild(rrow);
  const drawReviewer = (cur, allowedNow) => { rrow.textContent = "";
    [{ id: null, display: "The other agent" }, { id: "claude", display: "Claude Code" }].concat(choices).forEach((a) => {
      const b = el("button", "pchip", a.id ? "Always " + a.display : a.display); b.setAttribute("aria-pressed", String((cur || null) === a.id));
      const ok = !a.id || a.id === "claude" || allowedNow.includes(a.id);
      b.disabled = !ok; if (!ok) b.title = "Allow " + a.display + " above first.";
      b.addEventListener("click", async () => { try { const r = await post("/api/projects/agents", { cwd: c_cwd, reviewer: a.id });
        drawReviewer(r.reviewer, r.agents || []); toast(a.id ? a.display + " reviews " + c.project + "'s pull requests." : c.project + "'s pull requests are reviewed by an agent other than the author."); }
        catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
      rrow.appendChild(b); }); };
  drawReviewer(c.reviewer, c.agents || []);
  body.addEventListener("change", () => setTimeout(async () => { try { const r = (await api("/api/projects/card?cwd=" + encodeURIComponent(c_cwd))).card;
    drawPrimary(r.primary || "claude", r.agents || []); drawReviewer(r.reviewer, r.agents || []); } catch (_) {} }, 400));
}
// Second agents (docs/SECOND-AGENT.md): install state, how the owner pays (plan or a weekly cap), this week's turns, settings.
async function secondAgentsAdmin(body) {
  let r; try { r = await api("/api/agents/second"); } catch (e) { body.appendChild(el("div", "cmeta", e.message)); return; }
  body.textContent = "";
  body.appendChild(el("p", "ftext", "Claude Code works in every project. A second agent works only in projects whose card allows it, each session on its own branch in its own git worktree. On a plan it runs until the plan's own limit stops it, like Claude Code; paying per use, it stays within the weekly dollar cap you set here."));
  r.agents.forEach((a) => {
    const box = el("div", "secagent"); body.appendChild(box);
    box.appendChild(el("div", "label flabel", a.display + (a.vendor ? " · " + a.vendor : "")));
    box.appendChild(el("div", "cmeta", a.installed ? "Installed: " + a.path : "Not installed on this machine. Install it and sign in on the host screen (docs/SECOND-AGENT.md); Nightdesk never does either."));
    box.appendChild(el("div", "cmeta", "Allowed in " + a.projects + " project" + (a.projects === 1 ? "" : "s") + " (each project's card)."));
    const b = a.budget || {}; const plan = b.mode !== "cap";
    const pay = el("div", "picker"); [["plan", "Plan (subscription)", "Its plan's usage limit stops it, like Claude Code. Nightdesk holds nothing back."],
      ["cap", "Pay per use", "An API key: every turn costs money, so a weekly dollar cap keeps it in check."]].forEach(([k, t, tip]) => {
      const c = el("button", "pchip", t); c.title = tip; c.setAttribute("aria-pressed", String((plan ? "plan" : "cap") === k));
      c.addEventListener("click", async () => { try { await post("/api/agents/second", { agent: a.agent, mode: k }); secondAgentsAdmin(body); } catch (e) { toast(e.message, true); } });
      pay.appendChild(c); });
    box.appendChild(el("div", "cmeta", "How you pay for it:")); box.appendChild(pay);
    if (plan) { box.appendChild(el("div", "cmeta", "On a plan: it runs until the plan's own limit stops it, as Claude Code does. "
      + (b.turns ? "Reported this week: " + b.turns + " turn" + (b.turns === 1 ? "" : "s") + (b.spent ? ", $" + b.spent.toFixed(2) + " as Grok priced them (for information)." : ".") : "No turns yet this week.")));
    } else {
    box.appendChild(el("div", "cmeta", b.budget == null ? "No weekly cap: it does not run until you set one." :
      "This week: $" + (b.spent || 0).toFixed(2) + " of $" + Number(b.budget).toFixed(2) + " across " + b.turns + " turn" + (b.turns === 1 ? "" : "s") + "."));
    const row = el("div", "brow"); const inp = el("input", "finput bnum"); inp.type = "number"; inp.min = "0"; inp.step = "1"; inp.placeholder = "$ a week";
    if (b.budget != null) inp.value = b.budget;
    row.appendChild(inp);
    row.appendChild(btn("Save budget", "tiny", async () => { try { await post("/api/agents/second", { agent: a.agent, usd: inp.value.trim() });
      toast(inp.value.trim() ? a.display + "'s weekly cap is $" + inp.value.trim() + "." : a.display + " has no cap now, so it does not run."); secondAgentsAdmin(body); }
      catch (e) { if (e.message !== "signed out") toast(e.message, true); } }));
    box.appendChild(row);
    }
    if (!plan && b.unknown) { const u = el("div", "cmeta pwarn", b.unknown + " turn" + (b.unknown === 1 ? "" : "s") + " this week did not report a cost, so new work is held. ");
      u.appendChild(btn("Carry on", "tiny", async () => { try { await post("/api/agents/second", { agent: a.agent, carry_on: true }); secondAgentsAdmin(body); } catch (e) { toast(e.message, true); } }));
      box.appendChild(u); }
    // Grok reviews (owner items 801, 812): a weekly budget, a per-review cap, this week's spend from Grok's own records
    if (a.reviews) { const rv = a.reviews;
      box.appendChild(el("div", "label flabel", "Reviews by " + a.display));
      box.appendChild(el("div", "cmeta", "Diff-only by default: one reply with the change and its callers pasted in, no tools (nd review --deep for a full one). "
        + "This week (from Monday 00:00 UTC): $" + (rv.review_spent || 0).toFixed(2) + " of $" + Number(rv.review_budget).toFixed(2)
        + ", as Grok recorded it. Past the budget, or a review past the cap, Claude Code's reviewer takes it."));
      const rrow = el("div", "brow");
      const num = (v, ph, step) => { const i = el("input", "finput bnum"); i.type = "number"; i.min = "0"; i.step = step; i.placeholder = ph; i.value = v; return i; };
      const bi = num(rv.review_budget, "$ a week", "1"), ci = num(rv.review_cap, "$ a review", "0.25");
      rrow.append(el("span", "cmeta", "Weekly budget $"), bi, el("span", "cmeta", "Cap a review $"), ci,
        btn("Save", "tiny", async () => { try { const r = await post("/api/agents/second", { agent: a.agent, review_budget: bi.value.trim(), review_cap: ci.value.trim() });
          toast("Grok reviews: $" + r.review_budget.toFixed(2) + " a week, $" + r.review_cap.toFixed(2) + " a review."); secondAgentsAdmin(body); }
          catch (e) { if (e.message !== "signed out") toast(e.message, true); } }));
      box.appendChild(rrow);
      box.appendChild(el("div", "cmeta", "A full review stops after " + rv.review_steps + " steps, what the cap buys at about $0.085 a step (measured on past reviews)."));
    }
    if (a.permission_mode) box.appendChild(el("div", "cmeta", "Runs with permission mode " + a.permission_mode + "; refused: " + (a.deny.join(", ") || "nothing") + " (config.toml, [grok])."));
    // A plain note, and only when Claude Code's settings hold something beyond Nightdesk's own hook (chief, 2026-12-22).
    const c = a.compat_claude, off = c && c.hooks === false && c.skills === false && c.settings === false;
    if (a.installed && !off && (a.claude_extras || []).length)
      box.appendChild(el("div", "cmeta", "Grok also reads Claude Code's settings here (" + a.claude_extras.join(", ") + "). To keep its sessions separate, set hooks, skills and settings to false under [compat.claude] in ~/.grok/config.toml; Nightdesk never edits that file."));
  });
}
async function newProject(known) {
  const m = modal("New project", "narrow"); let wsPick = typeof state.ws === "number" ? state.ws : null, mode = "new";
  const label = (t) => m.body.appendChild(el("div", "label flabel", t));
  label("Workspace"); const wrow = el("div", "picker"); m.body.appendChild(wrow);
  const drawW = () => { wrow.textContent = ""; state.workspaces.concat([{ id: null, name: "Unassigned", colour: "#5a5852" }]).forEach((w) => {
    const c = el("button", "pchip", w.name); c.setAttribute("aria-pressed", String(wsPick === w.id)); c.addEventListener("click", () => { wsPick = w.id; drawW(); }); wrow.appendChild(c); }); };
  drawW();
  label("Folder"); const mrow = el("div", "picker"); m.body.appendChild(mrow);
  const newBox = el("div", "pnew"), oldBox = el("div", "pnew"); m.body.appendChild(newBox); m.body.appendChild(oldBox);
  // The usual parent folder: where most projects already live.
  const counts = {}; known.forEach((p) => { const parent = p.cwd.replace(/\/[^/]+\/?$/, ""); counts[parent] = (counts[parent] || 0) + 1; });
  const parentGuess = Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0] || "";
  newBox.appendChild(el("div", "cmeta", "Inside"));
  const parent = el("input", "finput"); parent.value = parentGuess; parent.spellcheck = false; newBox.appendChild(parent);
  newBox.appendChild(el("div", "cmeta", "Folder name"));
  const folder = el("input", "finput"); folder.placeholder = "my-new-project"; folder.maxLength = 80; folder.spellcheck = false; newBox.appendChild(folder);
  const preview = el("div", "cmeta"); newBox.appendChild(preview);
  const showPreview = () => { preview.textContent = folder.value.trim() ? "Creates " + parent.value.replace(/\/$/, "") + "/" + folder.value.trim() : ""; };
  folder.addEventListener("input", showPreview); parent.addEventListener("input", showPreview);
  oldBox.appendChild(el("div", "cmeta", "Path of a folder that already exists"));
  const path = el("input", "finput"); path.placeholder = parentGuess ? parentGuess + "/…" : "/path/to/folder"; path.spellcheck = false; oldBox.appendChild(path);
  label("Display name (optional)"); const name = el("input", "finput"); name.placeholder = "defaults to the folder name"; name.maxLength = 80; m.body.appendChild(name);
  label("What is it? (optional)"); const note = el("textarea", "finput pnote"); note.rows = 4; note.maxLength = CARD_NOTE_MAX;
  note.placeholder = "A few lines: what it is for, who it is for, anything a new session should know. The chief reads it, and every new session in the folder is handed it.";
  m.body.appendChild(note);
  const drawM = () => { mrow.textContent = ""; [["new", "Create a new folder"], ["old", "Use an existing folder"]].forEach(([k, t]) => {
    const c = el("button", "pchip", t); c.setAttribute("aria-pressed", String(mode === k)); c.addEventListener("click", () => { mode = k; drawM(); }); mrow.appendChild(c); });
    newBox.hidden = mode !== "new"; oldBox.hidden = mode !== "old"; };
  drawM();
  const go = async (thenSession) => {
    const body = mode === "new" ? { workspace_id: wsPick, parent: parent.value.trim(), folder: folder.value.trim(), name: name.value, note: note.value }
      : { workspace_id: wsPick, path: path.value.trim(), name: name.value, note: note.value };
    try { const r = await post("/api/projects", body); m.close(); toast("Project ready: " + r.cwd); await poll(); await load(); if (thenSession) newSession(r.cwd); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); }
  };
  m.foot.appendChild(btn("Cancel", "", () => m.close())); m.foot.appendChild(btn("Create", "", () => go(false))); m.foot.appendChild(btn("Create and start a session", "primary", () => go(true)));
  folder.focus();
}

// ---- Heatmap -------------------------------------------------------------
async function loadHeatmap() {
  const year = state.year || new Date().getFullYear(); const q = state.q.trim();
  const h = await api("/api/heatmap?year=" + year + wsAmp() + (q ? "&q=" + encodeURIComponent(q) : ""));
  const main = $("content"); main.textContent = "";
  const head = el("div", "heading"); const l = el("span", "label", q ? "Prompts with “" + q + "” per day" : "Prompts per day"); head.appendChild(l);
  const sorts = el("div", "sorts");
  (h.years.includes(year) ? h.years : h.years.concat([year]).sort()).forEach((y) => { const b = el("button", "", String(y)); b.setAttribute("aria-pressed", String(y === year));
    b.addEventListener("click", () => { state.year = y; state.day = null; load(); }); sorts.appendChild(b); });
  head.appendChild(sorts);
  const n = (k, one, many) => k.toLocaleString() + " " + (k === 1 ? one : many);
  head.appendChild(el("span", "note", n(h.turns, "prompt", "prompts") + " · " + n(h.sessions, "session", "sessions") + " · " + n(h.active_days, "day", "days")));
  main.appendChild(head);
  const max = Math.max(1, ...Object.values(h.days).map((d) => d.turns));
  const level = (n) => n === 0 ? 0 : Math.min(4, 1 + Math.floor(4 * Math.log(n) / Math.log(max + 1)));   // a log ramp: one huge day does not flatten the rest
  const wrap = el("div", "hwrap"); const grid = el("div", "hgrid");
  const iso = (d) => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  const first = new Date(year, 0, 1); const start = new Date(first); start.setDate(1 - first.getDay());
  const months = el("div", "hmonths"); let lastMonth = -1, col = 0; const today = iso(new Date());
  const info = el("div", "hinfo");
  const showDay = (key) => { const d = h.days[key]; info.textContent = key + ": " + (d ? d.turns + (d.turns === 1 ? " prompt" : " prompts") + " in " + d.sessions + (d.sessions === 1 ? " session" : " sessions") : "nothing typed"); };
  for (let d = new Date(start); d.getFullYear() <= year; col++) {
    const colEl = el("div", "hcol");
    for (let w = 0; w < 7; w++) {
      const key = iso(d); const inYear = d.getFullYear() === year; const n = inYear && h.days[key] ? h.days[key].turns : 0;
      const c = el("button", "hday l" + level(n) + (inYear ? "" : " out") + (key === state.day ? " sel" : "") + (key > today ? " future" : ""));
      if (inYear) { c.setAttribute("aria-label", key + ", " + n + " prompts"); c.addEventListener("click", () => { state.day = key;
          grid.querySelectorAll(".sel").forEach((x) => x.classList.remove("sel")); c.classList.add("sel"); showDay(key); });
        if (d.getDate() === 1 && d.getMonth() !== lastMonth) { lastMonth = d.getMonth(); const m = el("span", "", d.toLocaleString(undefined, { month: "short" })); m.style.gridColumn = String(col + 1); months.appendChild(m); } }
      else c.disabled = true;
      colEl.appendChild(c); d.setDate(d.getDate() + 1);
    }
    grid.appendChild(colEl);
    if (d.getFullYear() > year) break;
  }
  months.style.gridTemplateColumns = "repeat(" + (col + 1) + ", var(--hcell))";
  const days = el("div", "hdays"); ["S", "M", "T", "W", "T", "F", "S"].forEach((x) => days.appendChild(el("span", "", x)));
  const body = el("div", "hbody"); body.appendChild(days); const right = el("div"); right.appendChild(months); right.appendChild(grid); body.appendChild(right);
  wrap.appendChild(el("div", "hyear", String(year))); wrap.appendChild(body); main.appendChild(wrap);
  const leg = el("div", "hlegend"); leg.appendChild(el("span", "", "less")); for (let i = 0; i <= 4; i++) leg.appendChild(el("i", "hday l" + i)); leg.appendChild(el("span", "", "more"));
  if (h.busiest) leg.appendChild(el("span", "hbusy", "busiest day " + h.busiest.day + " · " + h.busiest.turns + " prompts"));
  main.appendChild(leg); main.appendChild(info);
  if (state.day) showDay(state.day); else info.textContent = h.turns ? "Click a day to see its count." + (q ? " Sessions, with Deep, shows the prompts themselves." : "")
    : q ? "No prompt in " + year + " has those words." : "Nothing was typed in " + year + ".";
}

// ---- Admin ---------------------------------------------------------------
const PALETTE = ["#ff5a1f", "#3b9eff", "#41c98a", "#b07cf7", "#e8c33c", "#ff6fa5", "#39c5cf", "#c9976b"];
const big = (n) => n >= 1e9 ? (n / 1e9).toFixed(2) + " billion" : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + " million" : n.toLocaleString();
// Admin search: open every section so its contents exist, then show only the sections and rows
// that mention the words. Sections fill in as their data arrives, so the filter runs again then.
let adminWatch = null;
function filterAdmin() {
  const main = $("content"); const words = state.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const has = (node) => { const t = node.textContent.toLowerCase(); return words.every((w) => t.includes(w)); };
  if (adminWatch) { adminWatch.disconnect(); adminWatch = null; }
  const folds = main.querySelectorAll("details.fold");
  folds.forEach((d) => {
    if (!words.length) { d.hidden = false; d.querySelectorAll("[data-sh]").forEach((n) => { n.hidden = false; delete n.dataset.sh; }); return; }
    if (!d.open) d.open = true;
    const titleHit = has(d.querySelector("summary"));
    const rows = d.querySelectorAll(".fbody > *");
    let any = titleHit;
    rows.forEach((n) => { const hit = titleHit || has(n); n.hidden = !hit; n.dataset.sh = "1"; if (hit) any = true; });
    d.hidden = !any;
  });
  let none = main.querySelector(".adminnone");
  if (words.length && ![...folds].some((d) => !d.hidden)) { if (!none) { none = el("div", "empty adminnone", "No setting mentions that."); main.appendChild(none); } }
  else if (none) none.remove();
  if (words.length) { adminWatch = new MutationObserver(() => { clearTimeout(adminWatch.t); adminWatch.t = setTimeout(filterAdmin, 120); });
    adminWatch.observe(main, { childList: true, subtree: true }); }
}
function fold(title, right, open, build) {
  const d = el("details", "fold"); d.open = !!open; const sm = el("summary"); sm.appendChild(el("span", "ftitle", title));
  if (right) sm.appendChild(el("span", "label right", right)); d.appendChild(sm);
  const body = el("div", "fbody"); d.appendChild(body); let built = false;
  const go = () => { if (!built && d.open) { built = true; build(body); } }; d.addEventListener("toggle", go); go(); return d;
}
async function loadAdmin() {
  const r = await api("/api/tokens?weeks=12" + wsAmp()); const main = $("content"); main.textContent = "";
  main.appendChild(fold("Look", "theme · motion · seasonal touches", false, (b) => lookAdmin(b)));
  main.appendChild(fold("Models", "tiers · who uses which · Claude Code's default", false, (b) => modelsAdmin(b)));
  main.appendChild(fold("Morning brief", "news on your topics · weekdays", false, (b) => newsAdmin(b)));
  main.appendChild(fold("Notifications", "phone and browser · quiet hours · other channels", false, (b) => notifyAdmin(b)));
  main.appendChild(fold("Clock", "night hours · budget · autopilot · checkpoints", false, (b) => clockAdmin(b)));
  main.appendChild(fold("Host screen", "sign-ins in the agents' browser, from here", false, (b) => screenAdmin(b)));
  main.appendChild(fold("Claude Code updates", "one update a night · sessions moved without losing context", false, (b) => updatesAdmin(b)));
  main.appendChild(fold("Named agents", "roles with their own desks", false, (b) => agentAdmin(b)));
  main.appendChild(fold("Agents", "second agents · plan or cap · where they may work", false, (b) => secondAgentsAdmin(b)));
  main.appendChild(fold("Workspaces", "group projects · set their order and colour", false, (b) => workspaceAdmin(b)));
  const outer = fold("Weekly token usage", (state.ws === null ? "every workspace" : wsLabel(state.ws)) + " · by week · newest first", true, (body) => {
    body.appendChild(fold("How it is counted", null, false, (b) => {
      ["Every reply Claude Code receives carries the vendor's own token figures. Nightdesk adds those figures up from the transcripts on this machine, once per reply. Nothing is estimated.",
       "“Tokens” is what was newly processed that week: input, output and cache writes. Cache reads (context that was already paid for and is read again) are shown beside it and not added in, because they would swamp everything else.",
       "Sub-agents a session started are counted and filed under that session's project. Their share is shown for each week.",
       "A week runs Monday to Sunday in this machine's time zone. Transcripts Claude Code has already deleted cannot be counted; whatever was imported before that stays.",
       "The allowance figure is the vendor's current reading for the 7-day window. Nightdesk does not yet keep a history of it, so past weeks show none."].forEach((t) => b.appendChild(el("p", "ftext", t)));
    }));
    if (!r.weeks.length) body.appendChild(el("div", "empty", "No token figures have been imported yet."));
    const seven = (r.agents[0] && r.agents[0].usage.windows.find((w) => w.key === "seven_day")) || null;
    r.weeks.forEach((w, idx) => {
      const allowance = idx === 0 && seven && seven.used_pct !== null ? "allowance used " + Math.round(seven.used_pct) + "% (7-day window now)" : "";
      body.appendChild(fold("Week of " + w.start + " to " + w.end + (idx === 0 ? " (this week so far)" : ""), allowance, idx === 0, (b) => {
        const colour = new Map(); w.projects.forEach((p, i) => colour.set(p.project, i < PALETTE.length - 1 ? PALETTE[i] : "#77746d"));
        const stack = el("div", "stack"); w.projects.forEach((p) => { if (!p.tokens) return; const seg = el("i", "", p.share >= 6 ? Math.round(p.share) + "%" : "");
          seg.style.width = p.share + "%"; seg.style.background = colour.get(p.project); seg.title = p.project + " " + p.share + "%"; stack.appendChild(seg); });
        b.appendChild(stack);
        const t = el("div", "ttable"); const hr = el("div", "trow thd"); ["What the tokens went to", "Share", "Replies", "Tokens", "Of which output", "Cache reads"].forEach((x) => hr.appendChild(el("span", "", x))); t.appendChild(hr);
        w.projects.forEach((p) => { const row = el("div", "trow"); const name = el("span", "tname"); const sw = el("i"); sw.style.background = colour.get(p.project); name.appendChild(sw); name.appendChild(document.createTextNode(p.project)); row.appendChild(name);
          [p.share === null ? DASH : p.share.toFixed(1) + "%", p.replies.toLocaleString(), big(p.tokens), big(p.output), big(p.cache_read)].forEach((x) => row.appendChild(el("span", "", x))); t.appendChild(row); });
        const tot = el("div", "trow ttot"); ["Counted on this machine", "", w.replies.toLocaleString(), big(w.tokens), big(w.output), big(w.cache_read)].forEach((x) => tot.appendChild(el("span", "", x))); t.appendChild(tot);
        b.appendChild(t);
        b.appendChild(el("p", "ftext", "Sub-agents account for " + (w.tokens ? (100 * w.sub_tokens / w.tokens).toFixed(1) + "%" : DASH) + " of this week's tokens."));
      }));
    });
  });
  main.appendChild(outer);
}

// ---- Markdown, safely ----------------------------------------------------
// Builds DOM nodes from a small subset of Markdown. Text only ever goes in through textContent,
// and a link is made only for an http or https address, so nothing in a reply can run here.
function mdInline(text, into) {
  const re = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\[[^\]\n]+\]\((https?:\/\/[^)\s]+)\))|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|(\*[^*\s][^*\n]*\*)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) into.appendChild(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (m[1]) into.appendChild(el("code", "", tok.slice(1, -1)));
    else if (m[2]) { const b = el("strong"); mdInline(tok.slice(2, -2), b); into.appendChild(b); }
    else if (m[3] || m[5]) { const a = el("a", "", m[3] ? tok.slice(1, tok.indexOf("](")) : tok); a.href = m[4] || tok; a.target = "_blank"; a.rel = "noopener noreferrer"; into.appendChild(a); }
    else if (m[6]) { const e = el("em"); mdInline(tok.slice(1, -1), e); into.appendChild(e); }
    last = m.index + tok.length;
  }
  if (last < text.length) into.appendChild(document.createTextNode(text.slice(last)));
}
// Everything sessions showed the owner (pictures and documents), as a list: newest first, each with Open and
// Download. Used by the Interact window's Files button and by a project's card.
function filesList(files, withSession) {
  const box = el("div", "flist");
  if (!files.length) { box.appendChild(el("div", "cmeta", "Nothing shared yet. Sessions share pictures, documents, audio, video and other files with nd show.")); return box; }
  files.forEach((f) => {
    const row = el("div", "frow"); const pic = f.type === "picture";
    if (f.type === "media") { const what = el("div", "fwhat"); what.appendChild(el("span", "fname", f.name));
      what.appendChild(el("span", "cmeta", mediaWhat(f) + " · " + sizeText(f.size) + " · " + ago(f.ts)
        + (withSession && f.session_name ? " · " + f.session_name + (f.project && f.project !== f.session_name ? " (" + f.project + ")" : "") : "")
        + (f.caption ? " · " + f.caption : "")));
      row.appendChild(what); const acts = el("div", "facts");
      if (f.kind !== "file") acts.appendChild(btn("Play", "tiny", () => mediaViewer(f)));
      acts.appendChild(mediaDownload(f, "btn tiny")); row.appendChild(acts); box.appendChild(row); return; }
    const name = pic ? (f.caption || "Picture " + f.id) : f.name;
    const what = el("div", "fwhat"); what.appendChild(el("span", "fname", name));
    what.appendChild(el("span", "cmeta", (pic ? "picture" : f.kind.toUpperCase()) + " · " + ago(f.ts) + (withSession && f.session_name ? " · " + f.session_name : "")
      + (!pic && f.caption ? " · " + f.caption : "")));
    row.appendChild(what);
    const acts = el("div", "facts");
    if (pic) { const a = el("a", "btn tiny", "Open"); a.href = "/api/shown/" + f.id; a.target = "_blank"; a.rel = "noopener noreferrer"; acts.appendChild(a); }
    else if (f.kind !== "pdf") acts.appendChild(btn("Open", "tiny", () => docViewer(f)));
    const dl = el("a", "btn tiny", "Download"); dl.href = pic ? "/api/shown/" + f.id : "/api/shared/" + f.id + "?download=1";
    dl.setAttribute("download", pic ? "picture-" + f.id + (f.kind === "png" ? ".png" : ".jpg") : f.name); dl.rel = "noopener"; acts.appendChild(dl);
    row.appendChild(acts); box.appendChild(row); });
  return box;
}
// Audio, video and other files a session shared (nd show; table media). Played from /api/media/N, which proves
// the bytes and honours ranges; anything that is not audio or video is a download only.
const AUDIO_KINDS = ["m4a", "mp3", "wav", "ogg", "flac"];
const UPLOAD_MAX_MB = 500;   // uploads.MAX_BYTES (a test checks they agree)
function sizeText(n) { return n < 1024 ? n + " bytes" : n < 1048576 ? Math.round(n / 1024) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(2) + " GB"; }
function mediaWhat(f) { return f.kind === "file" ? "file" : (AUDIO_KINDS.includes(f.kind) ? "audio" : "video") + " · " + f.kind.toUpperCase(); }
function mediaDownload(f, cls) { const a = el("a", cls, "Download"); a.href = "/api/media/" + f.id + "?download=1"; a.setAttribute("download", f.name); a.rel = "noopener"; return a; }
function mediaPlayer(f) {
  if (f.kind === "file") return null;
  const audio = AUDIO_KINDS.includes(f.kind), p = el(audio ? "audio" : "video", audio ? "shownaudio" : "shownvideo");
  p.controls = true; p.preload = "metadata"; if (!audio) p.playsInline = true; p.src = "/api/media/" + f.id; return p;
}
function mediaViewer(f) {
  const m = modal(f.name, "wide");
  m.body.appendChild(el("div", "cmeta", "Shared " + ago(f.ts) + (f.session_name ? " by " + f.session_name : "") + " · " + sizeText(f.size) + (f.caption ? " · " + f.caption : "")));
  const p = mediaPlayer(f); if (p) m.body.appendChild(p);
  m.foot.appendChild(mediaDownload(f, "btn")); m.foot.appendChild(btn("Close", "primary", () => { if (p) p.pause(); m.close(); }));
  return m;
}
function sharedMedia(x) {
  const div = el("div", "turn assistant shown sharedoc");
  div.appendChild(el("span", "label", "The session shared " + x.name + " " + ago(x.ts)));
  if (x.caption) div.appendChild(el("div", "cmeta", x.caption));
  const p = mediaPlayer(x); if (p) div.appendChild(p);
  const acts = el("div", "crow docacts"); acts.appendChild(mediaDownload(x, "btn tiny"));
  acts.appendChild(el("span", "cmeta", mediaWhat(x) + " · " + sizeText(x.size))); div.appendChild(acts);
  return div;
}
// Everything every session shared, newest first: the office's one Files list (Chief page, Files button).
async function officeFiles() {
  const m = modal("Files from every session", "narrow"); const holder = el("div"); holder.appendChild(el("div", "cmeta", "Loading…")); m.body.appendChild(holder);
  m.foot.appendChild(btn("Close", "", () => m.close()));
  try { const r = await api("/api/files" + (state.ws === null ? "" : "?ws=" + encodeURIComponent(wsVal())));
    holder.textContent = ""; holder.appendChild(filesList(r.files || [], true)); }
  catch (e) { holder.textContent = e.message; }
}
// A text document in its own window: it fills the window and scrolls inside it; Copy and Download stay beside
// Close at the bottom, whatever its length.
function docViewer(f) {
  const m = modal(f.name, "wide docwin");
  m.body.appendChild(el("div", "cmeta", "Shared " + ago(f.ts) + (f.session_name ? " by " + f.session_name : "") + (f.caption ? " · " + f.caption : "")));
  const body = el("div", "docbody docview"); body.appendChild(el("div", "cmeta", "Loading…")); m.body.appendChild(body);
  const draw = (t) => { body.textContent = ""; body.appendChild(f.kind === "md" ? md(t) : el("pre", "doctext", t)); };
  if (docText.has(f.id)) draw(docText.get(f.id));
  else fetch("/api/shared/" + f.id, { credentials: "same-origin" }).then((r) => r.ok ? r.text() : Promise.reject(new Error("Could not load it.")))
    .then((t) => { docText.set(f.id, t); draw(t); }).catch((e) => { body.textContent = e.message; });
  m.foot.appendChild(btn("Copy", "", async () => { const t = docText.get(f.id); if (t === undefined) return;
    try { await navigator.clipboard.writeText(t); toast("Copied " + f.name + "."); } catch (_) { toast("This browser would not copy it. Use Download.", true); } }));
  const dl = el("a", "btn", "Download"); dl.href = "/api/shared/" + f.id + "?download=1"; dl.setAttribute("download", f.name); dl.rel = "noopener";
  m.foot.appendChild(dl); m.foot.appendChild(btn("Close", "primary", () => m.close()));
  return m;
}
// A document a session handed the owner (nd show FILE.md|.txt|.pdf). Text is fetched once and drawn with
// textContent (markdown through md()); a PDF is offered as a download only.
const docText = new Map();
function sharedDoc(x) {
  const div = el("div", "turn assistant shown sharedoc");
  div.appendChild(el("span", "label", "The session shared " + x.name + " " + ago(x.ts)));
  if (x.caption) div.appendChild(el("div", "cmeta", x.caption));
  const kb = x.size < 1024 ? x.size + " bytes" : x.size < 1048576 ? Math.round(x.size / 1024) + " KB" : (x.size / 1048576).toFixed(1) + " MB";
  const acts = el("div", "crow docacts");
  const dl = el("a", "btn tiny", "Download"); dl.href = "/api/shared/" + x.id + "?download=1"; dl.setAttribute("download", x.name); dl.rel = "noopener";
  if (x.kind === "pdf") { div.appendChild(el("div", "cmeta", "PDF · " + kb + ". Download it to read it.")); acts.appendChild(dl); div.appendChild(acts); return div; }
  const body = el("div", "docbody"); body.appendChild(el("div", "cmeta", "Loading…")); div.appendChild(body);
  const copy = btn("Copy", "tiny", async () => { const t = docText.get(x.id); if (t === undefined) return;
    try { await navigator.clipboard.writeText(t); toast("Copied " + x.name + "."); } catch (_) { toast("This browser would not copy it. Use Download.", true); } });
  acts.appendChild(copy); acts.appendChild(dl); acts.appendChild(el("span", "cmeta", kb)); div.appendChild(acts);
  const draw = (t) => { body.textContent = ""; if (x.kind === "md") body.appendChild(md(t)); else body.appendChild(el("pre", "doctext", t)); };
  if (docText.has(x.id)) draw(docText.get(x.id));
  else fetch("/api/shared/" + x.id, { credentials: "same-origin" }).then((r) => r.ok ? r.text() : Promise.reject(new Error("Could not load it.")))
    .then((t) => { docText.set(x.id, t); draw(t); }).catch((e) => { body.textContent = e.message; });
  return div;
}
function md(text) {
  const root = el("div", "md"); const lines = text.replace(/\r/g, "").split("\n"); let i = 0, para = [];
  const flush = () => { if (!para.length) return; const p = el("p"); para.forEach((l, k) => { if (k) p.appendChild(el("br")); mdInline(l, p); }); root.appendChild(p); para = []; };
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) { flush(); const buf = []; i++; while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]); i++;
      const pre = el("pre"); pre.appendChild(el("code", "", buf.join("\n"))); root.appendChild(pre); continue; }
    const h = /^(#{1,6})\s+(.*)$/.exec(l);
    if (h) { flush(); const e = el("div", "mdh"); mdInline(h[2], e); root.appendChild(e); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      flush(); const wrap = el("div", "mdtable"); const t = el("table"); const tr = el("tr");
      cells(l).forEach((c) => { const th = el("th"); mdInline(c, th); tr.appendChild(th); }); t.appendChild(tr); i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { const r = el("tr"); cells(lines[i++]).forEach((c) => { const td = el("td"); mdInline(c, td); r.appendChild(td); }); t.appendChild(r); }
      wrap.appendChild(t); root.appendChild(wrap); continue; }
    const li = /^(\s*)([-*]|\d+\.)\s+(.*)$/.exec(l);
    if (li) { flush(); const ordered = /\d/.test(li[2]); const list = el(ordered ? "ol" : "ul");
      while (i < lines.length) { const x = /^(\s*)([-*]|\d+\.)\s+(.*)$/.exec(lines[i]);
        if (!x) { if (/^\s{2,}\S/.test(lines[i]) && list.lastChild) { list.lastChild.appendChild(el("br")); mdInline(lines[i].trim(), list.lastChild); i++; continue; } break; }
        const item = el("li"); if (x[1].length >= 2) item.className = "sub"; mdInline(x[3], item); list.appendChild(item); i++; }
      root.appendChild(list); continue; }
    if (!l.trim()) { flush(); i++; continue; }
    para.push(l); i++;
  }
  flush(); return root;
}

// ---- Broadcast and Agent mail ---------------------------------------------
async function broadcast() {
  let r; try { r = await api("/api/sessions?scope=live&limit=200" + wsAmp()); } catch (e) { return toast(e.message, true); }
  const live = r.sessions.filter((s) => s.status === "live");
  const m = modal("Broadcast", "narrow"); const picked = new Set(live.filter((s) => s.managed !== false).map((s) => s.session_id));
  const head = el("div", "heading"); const count = el("span", "label"); head.appendChild(count);
  const all = btn("All", "tiny", () => { live.forEach((s) => s.managed !== false && picked.add(s.session_id)); draw(); });
  const none = btn("None", "tiny", () => { picked.clear(); draw(); }); const right = el("span", "right"); right.appendChild(all); right.appendChild(none); head.appendChild(right);
  m.body.appendChild(head); const list = el("div", "blist"); m.body.appendChild(list);
  const draw = () => { list.textContent = ""; count.textContent = picked.size + " of " + live.length + " sessions";
    live.forEach((s) => { const row = el("label", "brow" + (s.managed === false ? " off" : "")); const cb = el("input"); cb.type = "checkbox";
      cb.checked = picked.has(s.session_id); cb.disabled = s.managed === false;
      cb.addEventListener("change", () => { cb.checked ? picked.add(s.session_id) : picked.delete(s.session_id); count.textContent = picked.size + " of " + live.length + " sessions"; });
      row.appendChild(cb); row.appendChild(el("span", "tag", "#" + s.agent)); row.appendChild(el("span", "bname", titleOf(s)));
      row.appendChild(el("span", "cmeta right", s.managed === false ? "outside Nightdesk" : s.project || "")); list.appendChild(row); });
    if (!live.length) list.appendChild(el("div", "empty", "No session is running.")); };
  draw();   // the ticks start fresh every time; last time's choices are never remembered
  m.body.appendChild(el("div", "label flabel", "Message"));
  const comp = composer("what every ticked session should hear"); m.body.appendChild(comp.wrap);
  m.body.appendChild(el("p", "cmeta", "Each session gets it as its next turn, marked as a broadcast from you, as soon as it is idle. Busy sessions get it when they finish."));
  m.onclose = () => comp.clear();
  m.foot.appendChild(btn("Cancel", "", () => m.close()));
  m.foot.appendChild(btn("Send", "primary", async () => {
    if (comp.busy()) return toast("An attachment is still uploading.");
    try { const out = await post("/api/broadcast", { sessions: [...picked], text: comp.text() }); m.close(); toast("Queued for " + out.queued + " sessions."); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } }));
}
async function mailLog() {
  const m = modal("Agent mail", "wide"); let kind = "", q = "";
  const head = el("div", "heading"); const count = el("span", "label"); head.appendChild(count); const chips = el("div", "sorts"); head.appendChild(chips);
  head.appendChild(btn("Reload", "tiny right", () => load())); m.body.appendChild(head);
  const search = el("input", "finput"); search.placeholder = "search the messages"; m.body.appendChild(search);
  const list = el("div", "mlist"); m.body.appendChild(list);
  m.body.appendChild(el("p", "cmeta", "Everything sent to sessions through Nightdesk, by you and between sessions. Nothing here can send or delete."));
  m.foot.appendChild(btn("Close", "", () => m.close()));
  let timer = null; search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { q = search.value; load(); }, 250); });
  const who = (name, id) => { const s = el("span", "mwho"); s.appendChild(el("span", "tag" + (id === "owner" ? " white" : ""), id === "owner" ? "#owner" : "#claude")); s.appendChild(el("span", "bname", name)); return s; };
  async function load() {
    let r; try { r = await api("/api/messages?limit=300&kind=" + kind + "&q=" + encodeURIComponent(q)); } catch (e) { list.textContent = e.message; return; }
    count.textContent = r.total + (r.total === 1 ? " message" : " messages");
    chips.textContent = ""; [["", "All"], ["mail", "Between sessions"], ["reply", "Your replies"], ["broadcast", "Broadcasts"]].forEach(([k, label]) => {
      const b = el("button", "", label + (k ? " " + (r.counts[k] || 0) : "")); b.setAttribute("aria-pressed", String(kind === k)); b.addEventListener("click", () => { kind = k; load(); }); chips.appendChild(b); });
    list.textContent = "";
    r.messages.forEach((x) => { const row = el("div", "mrow"); const top = el("div", "mtop");
      top.appendChild(el("span", "cmeta", stamp(x.ts))); top.appendChild(who(x.sender_name, x.sender)); top.appendChild(el("span", "cmeta", "→")); top.appendChild(who(x.to_name, x.to));
      const k = el("span", "mkind", x.kind + (x.state === "delivered" ? "" : " · " + x.state)); if (x.note) k.title = x.note; top.appendChild(k);
      row.appendChild(top); row.appendChild(el("div", "mtext", x.text)); list.appendChild(row); });
    if (!r.messages.length) list.appendChild(el("div", "empty", q || kind ? "No message matches." : "Nothing has been sent yet."));
  }
  await load();
}

// ---- Admin: named agents ----------------------------------------------------
function agentAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "A named agent is a role with its own instructions and memory. Installing one copies a template into your Claude Code agents folder, where you can edit it. It then appears in the office; click it there to call it to its desk."));
  api("/api/agents").then((r) => {
    r.templates.forEach((t) => {
      const row = el("div", "wsrow"); row.appendChild(el("span", "ftitle", t.template === "blank" ? "Blank role" : t.template));
      row.appendChild(el("span", "cmeta agdesc", t.description));
      const have = r.installed.includes(t.template);
      if (t.template === "blank") {
        const n = el("input", "finput"); n.placeholder = "name, like builder"; n.maxLength = 40; row.appendChild(n);
        row.appendChild(btn("Create", "primary", async () => { try { await post("/api/agents", { template: "blank", name: n.value.trim() }); toast("Created. Edit its file to describe the role."); poll(); agentAdmin(body); } catch (e) { toast(e.message, true); } }));
      } else if (have) row.appendChild(el("span", "wstag", r.desks[t.template] ? "at a desk" : "installed"));
      else row.appendChild(btn("Install", "primary", async () => { try { await post("/api/agents", { template: t.template }); toast("Installed. It is now in the office."); poll(); agentAdmin(body); } catch (e) { toast(e.message, true); } }));
      body.appendChild(row);
    });
    const others = r.installed.filter((n) => !r.templates.some((t) => t.template === n));
    if (others.length) body.appendChild(el("p", "ftext", "Also installed: " + others.join(", ") + "."));
    body.appendChild(el("p", "cmeta", "Agent files live in " + r.folder + ". Desks run in " + r.office + "."));
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}

// ---- the chief's whiteboard ------------------------------------------------
// After a window closes, show what changed while it was open.
function refreshView() { if (modalOpen()) return; if (state.tab === "chief") { boardState.key = ""; refreshBoard(); } else if (state.tab === "sprint" || state.tab === "sessions") load(); }
function markChiefTab(n) {   // the tab glows while anything waits on the owner
  if (n === undefined) n = state.waiting || 0;
  if (typeof state.waiting === "number" && state.waiting > 0 && n === 0) celebrate();   // seen to reach zero, not loaded at zero
  state.waiting = n;
  const t = document.querySelector('.tab[data-tab="chief"]'); if (!t) return;
  t.classList.toggle("glow", n > 0); t.textContent = n > 0 ? "Chief · " + n : "Chief";
}
const boardState = { day: null, done: null, doneProject: "", folds: null, open: new Set(), answered: false, key: "", editing: false };
// Call the chief (owner, item 521): the server installs the chief agent first if there is no desk and no file.
function callChief() {
  act(() => post("/api/desks/chief/call", { install: true }), "Calling the chief to its desk. If Claude Code asks to trust its folder, answer on its card under Now.");
}
async function refreshBoard() {
  if (boardState.editing || document.querySelector(".chalk .inline")) return;   // never redraw under the owner's typing
  if (state.q.trim()) {          // the search box on the Chief tab searches every line the board ever had
    try { const r = await api("/api/board/search?ws=" + wsVal() + "&q=" + encodeURIComponent(state.q));
      const key = JSON.stringify(["search", r]); if (key !== boardState.key) { boardState.key = key; drawBoardSearch(r); } } catch (_) {}
    return;
  }
  try { const [v, rg] = await Promise.all([api("/api/board?ws=" + wsVal() + (boardState.day ? "&day=" + boardState.day : "")
      + (boardState.done ? "&done_from=" + boardState.done.from + "&done_to=" + boardState.done.to : "")),
      api("/api/registers?ws=" + wsVal()).catch(() => null)]);
    if (state.firstLook) { state.firstLook = false;
      if (state.tab === "chief" && emptyBoard(v)) { state.tab = "sprint"; drawFrame(); load(); return; } }
    boardState.regs = rg;
    const sh = state.shell || {}; const key = JSON.stringify([v, sh.switches, sh.routines, rg]); if (key !== boardState.key) { boardState.key = key; drawBoard(v); } } catch (_) {}
}
async function loadBoard() { boardState.key = ""; await refreshBoard(); }
const STATE_WORDS = { open: "waiting", answered: "answered", parked: "parked", done: "done", dismissed: "dismissed", withdrawn: "replaced" };
function drawBoardSearch(r) {
  const main = $("content"); main.textContent = "";
  const head = el("div", "bhead"); head.appendChild(el("span", "section-name", "Whiteboard search"));
  head.appendChild(el("span", "cmeta", r.total + (r.total === 1 ? " line" : " lines") + " with “" + r.q + "”" + (r.total > r.results.length ? ", newest " + r.results.length + " shown" : "")));
  const right = el("span", "right bacts"); right.appendChild(btn("Clear", "", () => { $("q").value = ""; state.q = ""; loadBoard(); })); head.appendChild(right);
  main.appendChild(head);
  const box = el("div", "chalk searchres"); const col = el("div", "ccol"); box.appendChild(col); main.appendChild(box);
  if (!r.results.length) col.appendChild(el("div", "cempty", "No line on the board, on any day, has those words."));
  r.results.forEach((it) => { const wrap = el("div", "sres");
    const st = it.answer && it.state !== "open" ? it.answer : (STATE_WORDS[it.state] || it.state);
    const go = it.state === "open" && (it.kind === "decision" || it.kind === "rule") ? btn("Go to it", "tiny", () => { $("q").value = ""; state.q = ""; loadBoard().then(() => goItem(it.id)); }) : null;
    wrap.appendChild(boardRow({ num: it.id, text: lineText(it), meta: [el("span", "ans " + (it.answer || "") + " sstate", st),
      el("span", "cmeta", (it.kind === "task" ? (it.yours ? "your to-do" : "in process") : it.kind) + " · " + new Date(it.created_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })), sessionChip(it)], acts: [go] }));
    const more = []; if (it.detail) more.push(it.detail); if (it.recommendation) more.push("Recommends: " + it.recommendation);
    (it.chats || []).forEach((p) => more.push("You (" + p.action.toUpperCase() + "): " + p.text));
    if (more.length) wrap.appendChild(el("div", "cmeta sdetail", more.join("\n")));
    col.appendChild(wrap); });
}
async function pressItem(id, action, extra) {
  try { const r = await post("/api/items/" + id + "/press", Object.assign({ action }, extra || {})); toast(r.chief); boardState.key = ""; await refreshBoard(); await poll(); return true; }
  catch (e) { if (e.message !== "signed out") toast(e.message, true); return false; }
}
// Days as YYYY-MM-DD, moved by whole days without the time zone getting in the way.
function dayShift(day, n) { const d = new Date(day + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
function dayLabel(day, today) {
  if (day === today) return "Today"; if (day === dayShift(today, -1)) return "Yesterday";
  return new Date(day + "T12:00:00Z").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}
// A folded section stays folded on every tab and device (prefs.save_fold); Waiting on you is never folded.
const NEVER_FOLDED = ["waiting-on-you"];
function chalkSection(title, count, open, build, extraHead) {
  // Each section is a framed panel on the board grid: its key places it (app.css), "hot" lights a non-empty one.
  const key = title.toLowerCase().replace(/[^a-z]+/g, "-").replace(/^-|-$/g, "");
  const d = el("details", "csec s-" + key + (typeof count === "number" && count > 0 ? " hot" : "")); d.open = open; const sm = el("summary"); sm.appendChild(el("span", "chead", title));
  sm.appendChild(el("span", "ccount", String(count))); if (extraHead) sm.appendChild(extraHead); d.appendChild(sm);
  const body = el("div", "cbody"); build(body); d.appendChild(body);
  const folds = boardState.folds || {};
  if (NEVER_FOLDED.includes(key)) { d.open = true; sm.addEventListener("click", (e) => e.preventDefault()); sm.classList.add("fixed"); return d; }
  if (folds[key] !== undefined) d.open = !folds[key];
  sm.title = "Click to fold or open this section. It stays that way on every device.";
  sm.addEventListener("click", (e) => {
    if (e.target.closest("button, a, input, select")) return;
    const folded = d.open;             // the click is about to flip it
    boardState.folds = Object.assign({}, boardState.folds, { [key]: folded });
    post("/api/board/fold", { section: key, folded }).then((r) => { if (r && r.folds) boardState.folds = r.folds; })
      .catch((err) => { if (err.message !== "signed out") toast("Folded here, but it could not be saved for your other devices.", true); }); });
  return d;
}
function lineMore(it, li) {
  const has = it.detail || it.recommendation || it.reasoning; if (!has) return null;
  const b = el("button", "more", boardState.open.has(it.id) ? "\u25BE less" : "\u25B8 more");
  b.addEventListener("click", () => { boardState.open.has(it.id) ? boardState.open.delete(it.id) : boardState.open.add(it.id); boardState.key = ""; refreshBoard(); });
  if (boardState.open.has(it.id)) {
    const m = el("div", "cmore");
    if (it.recommendation) { const r = el("div", "crec"); r.appendChild(el("span", "label", "Recommends")); r.appendChild(md(it.recommendation)); m.appendChild(r); }
    if (it.reasoning) { const r = el("div", "crec"); r.appendChild(el("span", "label", "Why")); r.appendChild(md(it.reasoning)); m.appendChild(r); }
    if (it.detail) m.appendChild(md(it.detail));
    m.appendChild(el("div", "cmeta", "Item " + it.id + " · from " + it.by_name + " · " + ago(it.created_at)));
    li.after(m);
  }
  return b;
}
function sessionChip(it) {
  if (!it.session_id) return null;
  const c = el("button", "wstag cses", it.session_name || "session"); c.title = "Open this session"; c.addEventListener("click", () => interact(it.session_id)); return c;
}
function goItem(id) {
  const t = document.querySelector('[data-item="' + id + '"]'); if (!t) return toast("Item " + id + " is not on this view.");
  t.scrollIntoView({ block: "center", behavior: "smooth" }); t.classList.add("flash"); setTimeout(() => t.classList.remove("flash"), 1600);
}
// Every line shows its permanent number, so "follows 41" and the chief's "item 41" can be found.
function lineText(it) { return el("span", "ctext2", it.summary); }
// One row anatomy for every board panel (app.css .cline2): a lead column (the number, a tick or an id
// badge), the words, one quiet meta line (badges, project, history, "more"), and the buttons on the right.
function boardRow(o) {
  const li = el(o.tag || "div", "cline2" + (o.cls ? " " + o.cls : ""));
  const lead = o.lead || el("span", "cnum", o.num != null ? String(o.num) : ""); lead.classList.add("clead"); li.appendChild(lead);
  const t = typeof o.text === "string" ? el("span", "ctext2", o.text) : o.text; t.classList.add("ctext2"); li.appendChild(t);
  (o.meta || []).forEach((p) => { if (p) metaOf(li).appendChild(p); });
  const acts = (o.acts || []).filter(Boolean);
  if (acts.length) { const a = el("span", "cbtns"); acts.forEach((b) => a.appendChild(b)); li.appendChild(a); }
  return li;
}
function metaOf(li) {
  let m = li.querySelector(":scope > .cmeta2"); if (m) return m;
  m = el("div", "cmeta2"); li.insertBefore(m, li.querySelector(":scope > .cbtns")); return m;
}
// A board line in its own holder (data-item, so "follows N" can find it); "more" opens below the row.
function itemRow(it, o) {
  const wrap = el("div", "citem"); wrap.dataset.item = it.id;
  const li = boardRow(Object.assign({ num: it.id, text: lineText(it) }, o)); wrap.appendChild(li);
  const more = lineMore(it, li); if (more) metaOf(li).appendChild(more);
  return wrap;
}
const FATE = { open: "waiting", parked: "parked", answered: "answered", done: "done", withdrawn: "replaced", dismissed: "dismissed" };
function afterLine(it) {
  const trail = it.trail || [], next = it.followed_by || [];
  if (!trail.length && !next.length && !it.follows) return null;
  const a = el("span", "cafter");
  if (it.follows) { const p = it.follows_item || { id: it.follows, summary: "", state: "" };
    const fate = p.state === "answered" && p.answer ? "you said " + p.answer.toUpperCase() : FATE[p.state] || p.state;
    const f = btn("follows " + p.id + (fate ? " · " + fate : ""), "tiny link", () => {
      if (document.querySelector('[data-item="' + p.id + '"]')) return goItem(p.id);
      const li = f.closest(".cline2"), open = li.nextElementSibling;
      if (open && open.classList.contains("cfollow")) return open.remove();
      const box = el("div", "cfollow"); box.appendChild(el("span", "cnum", String(p.id))); box.appendChild(document.createTextNode(p.summary));
      box.appendChild(el("span", "cmeta", " · " + (fate || "earlier"))); li.after(box); });
    f.title = p.summary ? "Follows " + p.id + ": " + p.summary : "Follows item " + p.id; a.appendChild(f); }
  const t = trail[0];
  if (t) { const told = t.state !== "open" && t.state !== "answered";
    const s = el("span", "ctrail " + (t.state === "open" ? "live" : told ? "warn" : "ok"), t.to_name + ": " + t.words + (told ? " · chief told" : ""));
    s.title = (t.state === "open" ? "Sent " : "Closed ") + ago(t.state === "open" ? t.opened_at : t.closed_at); a.appendChild(s); }
  next.forEach((f) => { const w = { open: f.kind === "task" ? "in process" : "waiting on you", parked: "parked", answered: "answered", done: "done" }[f.state] || f.state;
    const b = btn("→ " + f.id + " " + w, "tiny link", () => goItem(f.id)); b.title = f.summary; a.appendChild(b); });
  return a;
}
// A line that needs the owner on the host screen keeps its button until the session reports
// back, whether they press YES before or after signing in.
function screenBtn(it, cls) {
  if (!it.screen) return null;
  const b = btn("Open host screen", cls || "", () => {
    if (!(state.shell && state.shell.switches && state.shell.switches.host_screen)) return toast("Turn on the host screen in Admin first.", true);
    hostScreen(); });
  b.title = "This needs you in the agents' browser on this machine. Do it there; press Yes before or after."; return b;
}
// The owner finished the step on the host screen: tell the session that asked (and the chief). Not a press:
// the line is unchanged and closes when the session reports back (board.screen_done).
function screenDoneBtn(it) {
  if (!it.screen) return null;
  const b = btn("Done on screen", "", async () => {
    try { const r = await post("/api/items/" + it.id + "/screen-done", {});
      toast("Told " + r.told.join(" and ") + "."); boardState.key = ""; await refreshBoard(); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
  b.title = "You finished it on the host screen: tell " + (it.asker_name || "the session") + " to check and carry on"; return b;
}
// Who asked for the host screen and what it is doing now, so the owner can see it pick the step up.
// The session that asked: always on a host-screen line; on a decision only when it is not working (idle, or
// stopped at a question), because that is the session your answer may be holding up.
function askerChip(it) {
  if (!it.asker_name) return null;
  const a = it.asker_activity, held = !it.screen && (a === "idle" || a === "waiting");
  if (!it.screen && !held) return null;
  const c = el("button", "wstag cses ctrail" + (a === "working" ? " live" : a === "ended" || held ? " warn" : ""), it.asker_name + ": " + (a || "unknown"));
  c.title = held ? "The session that asked is not working: it may be waiting on your answer. Open it" : "What the session that asked is doing now. Open it";
  const sid = it.session_id || it.created_by; c.addEventListener("click", () => interact(sid)); return c;
}
// A YES on a host-screen line stays in process, with its button, until a session closes it or a
// follow-up replaces it (board.signing_in): the sign-in is under way and the owner can watch it.
function screenOpen(it) { return (boardState.signing || []).includes(it.id); }
// How long a decision has waited, from when it was asked. Oldest is first (board.view orders by id).
function waitedChip(it) {
  const s = (Date.now() - Date.parse(it.created_at)) / 1000; if (!isFinite(s)) return null;
  const t = s < 3600 ? Math.max(1, Math.floor(s / 60)) + "m" : s < 86400 ? Math.floor(s / 3600) + "h" : Math.floor(s / 86400) + "d";
  const c = el("span", "waited" + (s >= 3600 ? " long" : ""), "waiting " + t); c.title = "Asked " + new Date(it.created_at).toLocaleString(); return c;
}
function waitingLine(it) {
  let wrap = null;
  const yes = btn("Yes", "yes", () => pressItem(it.id, "yes")); yes.title = it.kind === "rule" ? "Agree the rule" : "Yes";
  wrap = itemRow(it, { meta: [waitedChip(it), it.kind === "rule" ? el("span", "rulechip", "rule") : null, askerChip(it) || sessionChip(it), afterLine(it)],
    acts: [screenBtn(it, "primary"), screenDoneBtn(it), yes, btn("No", "", () => pressItem(it.id, "no")),
      btn("Later", "", () => laterMenu(it, wrap)), btn("Chat", "", () => chatBox(it, wrap, "chat"))] });
  return wrap;
}
// A session stopped at a question or permission check in its own window (board.view's in_window): its own
// --session-own-window ask (an item), or a question read from its screen (no item). Answered there, not here;
// the line goes when the session moves on.
function windowLine(it) {
  const open = btn("Open its window", "primary", () => interact(it.session_id));
  open.title = "Its question, with the answer buttons, is in its window.";
  const text = (it.session_name || "A session") + " is waiting for your OK in its window: " + it.summary;
  if (it.id) return itemRow(it, { text, meta: [waitedChip(it), afterLine(it)], acts: [open] });
  return boardRow({ text, meta: [waitedChip({ created_at: new Date(it.since * 1000).toISOString() })], acts: [open] });
}
function laterMenu(it, wrap) {
  if (wrap.querySelector(".inline")) return wrap.querySelector(".inline").remove();
  const box = el("div", "inline"); box.appendChild(el("span", "cmeta", "Bring it back"));
  [["hour", "in an hour"], ["tomorrow", "tomorrow morning"], ["week", "in a week"]].forEach(([k, t]) =>
    box.appendChild(btn(t, "", () => pressItem(it.id, "later", { later: k }))));
  box.appendChild(btn("Cancel", "", () => box.remove())); wrap.appendChild(box);
}
// askSession: an In process line can also go straight to the session doing the work (when it names one).
function chatBox(it, wrap, action, askSession) {
  if (wrap.querySelector(".inline")) return wrap.querySelector(".inline").remove();
  const toSession = askSession && it.session_id;
  const box = el("div", "inline col"); const t = el("textarea", "msg");
  t.placeholder = action === "reply" ? "your reply to this note" : toSession ? "a question or a change: ask " + (it.session_name || "the session") + " directly, or the chief" : "what you want to tell the chief about this";
  t.maxLength = 20000; box.appendChild(t); const row = el("div", "crow");
  const send = async () => { if (!t.value.trim()) return; if (await pressItem(it.id, action, { text: t.value })) box.remove(); };
  const ask = async () => { if (!t.value.trim()) return;
    try { const r = await post("/api/sessions/" + it.session_id + "/reply", { text: t.value, item: it.id }); box.remove();
      toast(r.state === "delivered" ? "Sent to " + (it.session_name || "the session") + ". Its answer comes to your whiteboard."
        : "Queued for " + (it.session_name || "the session") + (r.note ? ": " + r.note : ".") + " Its answer comes to your whiteboard.");
      boardState.key = ""; refreshBoard(); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  t.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); (toSession ? ask : send)(); } });
  row.appendChild(btn("Cancel", "", () => box.remove()));
  if (toSession) { row.appendChild(btn("Ask the chief", "", send)); row.appendChild(btn("Ask " + (it.session_name || "the session"), "primary", ask)); }
  else row.appendChild(btn("Send", "primary", send));
  box.appendChild(row); wrap.appendChild(box); t.focus();
}
function drawBoard(v) {
  const main = $("content"); main.textContent = "";
  boardState.folds = v.folds || boardState.folds || {};
  const head = el("div", "bhead"); head.appendChild(el("span", "section-name", "Chief's whiteboard"));
  const rl = (state.shell && state.shell.routines) || { healthy: 0, total: 0, bad: [] };
  const routines = btn("routines " + rl.healthy + "/" + rl.total, "pill rlight " + (rl.bad.length ? "bad" : "ok"), () => { boardState.routines = !boardState.routines; boardState.key = ""; refreshBoard(); });
  routines.title = rl.bad.length ? "Not healthy: " + rl.bad.join(", ") : "Every routine is healthy. Click to see them."; routines.setAttribute("aria-pressed", String(!!boardState.routines)); head.appendChild(routines);
  const right = el("span", "right bacts");
  const ap = (state.shell && state.shell.switches) || {};
  const auto = btn("autopilot " + (ap.autopilot ? "on" : "off"), "pill" + (ap.autopilot ? " live" : ""), async () => {
    try { await post("/api/clock", { autopilot: ap.autopilot ? "0" : "1" }); await poll(); boardState.key = ""; refreshBoard();
      toast(ap.autopilot ? "Autopilot off." : "Autopilot on: Nightdesk watches every session and wakes the chief when something changes, at most every " + (ap.autopilot_gap || 20) + " minutes, in the autopilot hours."); }
    catch (e) { toast(e.message, true); } });
  auto.title = "When on, Nightdesk watches every session (that costs nothing) and wakes the chief when a turn finishes, a session is stuck at a prompt, one stops unexpectedly or a routine fails: at most every " + (ap.autopilot_gap || 20) + " minutes, within the autopilot hours, while the chief is idle (Admin, Clock)." + (ap.autopilot_note ? " " + ap.autopilot_note : ""); right.appendChild(auto);
  const chief = v.chief;
  right.appendChild(btn("Open", chief && chief.lit ? "primary" : "", () => {
    if (chief && chief.lit) return interact(chief.session_id);
    callChief();
  }));
  const talk = btn("Talk", "", () => quickChat(chief)); talk.title = "A quick question to the small model, or a message to the chief."; right.appendChild(talk);
  if (ap.host_screen) { const sc = btn("Screen", "", () => hostScreen()); sc.title = "The host's desktop, where the agents' browser runs: for sign-ins only you can do."; right.appendChild(sc); }
  const fl = btn("Files", "", () => officeFiles()); fl.title = "Everything sessions have shared with you: pictures, documents, audio, video and other files."; right.appendChild(fl);
  right.appendChild(btn("Poke", "", () => act(() => post("/api/board/poke"), "Poked. The chief will bring the board up to date.")));
  head.appendChild(right); main.appendChild(head);
  if (boardState.routines) { const holder = el("div"); main.appendChild(holder); drawRoutines(holder); }
  if (!chief) { const n = el("div", "bnote nochief");
    n.appendChild(el("span", "", "No chief yet. The chief keeps this whiteboard: it brings you decisions to answer YES or NO, follows up on your sessions and tells you when one needs you. It runs as a Claude Code session on your plan. Until it comes, the board shows only what sessions put on it."));
    const call = btn("Call the chief", "tiny primary", () => callChief()); call.title = "Installs the chief agent if it is missing (in Claude Code's agents folder; an existing file is never replaced) and starts its session."; n.appendChild(call); main.appendChild(n); }
  if (v.day !== v.today) { const n = el("div", "bnote"); n.appendChild(el("span", "", "Showing " + v.day + ".")); n.appendChild(btn("Back to today", "tiny", () => { boardState.day = null; loadBoard(); })); main.appendChild(n); }

  const chalk = el("div", "chalk"); const col = el("div", "ccol cgrid"); const side = el("div", "cside"); chalk.appendChild(col); chalk.appendChild(side);
  const inWin = v.in_window || [];
  if (v.day === v.today) col.appendChild(chalkSection("Waiting on you", v.waiting.length + inWin.length, true, (b) => {
    v.waiting.forEach((it) => b.appendChild(waitingLine(it)));
    inWin.forEach((it) => b.appendChild(windowLine(it)));
    if (!v.waiting.length && !inWin.length) { b.appendChild(el("div", "inboxzero", "Inbox zero.")); b.appendChild(el("div", "cempty", "Nothing is waiting on you.")); }
  }));
  // Work a YES handed to the owner, or a to-do the chief gave them: theirs until they press Done.
  if (v.day === v.today && (v.yours || []).length) col.appendChild(chalkSection("You said you'd do", v.yours.length, true, (b) => {
    v.yours.forEach((it) => { let wrap = null;
      const d = btn("Done", "yes", () => pressItem(it.id, "done")); d.title = "Tell the chief you have done it";
      wrap = itemRow(it, { meta: [it.kind !== "task" ? el("span", "ans yes", "yes") : null, sessionChip(it), afterLine(it)],
        acts: [screenBtn(it, ""), d, btn("Chat", "", () => chatBox(it, wrap, "chat", true))] });
      b.appendChild(wrap); });
  }));
  // Waiting on others: what the work needs from someone outside the office. 'chase?' once its days pass.
  const others = v.waiting_others || [];
  if (v.day === v.today && others.length) col.appendChild(chalkSection("Waiting on others", others.length, true, (b) => {
    others.forEach((it) => { let wrap = null;
      const since = el("span", "ctrail", "on " + it.waiting_on + " · since " + new Date(it.created_at).toLocaleDateString(undefined, { day: "numeric", month: "short" }));
      const chase = it.chase ? el("span", "ctrail warn", "chase?") : null;
      if (chase) chase.title = "Waiting longer than " + it.chase_days + (it.chase_days === 1 ? " day" : " days") + ". The chief asks you whether to nudge.";
      const d = btn("Done", "yes", () => pressItem(it.id, "done")); d.title = "The answer came: close this line and tell the chief";
      wrap = itemRow(it, { meta: [since, chase, sessionChip(it), afterLine(it)],
        acts: [d, btn("Chat", "", () => chatBox(it, wrap, "chat", true))] });
      b.appendChild(wrap); });
  }));
  const rg = boardState.regs;
  if (rg && v.day === v.today && rg.registers.length) col.appendChild(registerSection(rg));
  if (v.parked.length && v.day === v.today) col.appendChild(chalkSection("Parked", v.parked.length, false, (b) => v.parked.forEach((it) => {
    b.appendChild(itemRow(it, { meta: [el("span", "cmeta", "back " + new Date(it.parked_until * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }))],
      acts: [btn("Bring back now", "", () => pressItem(it.id, "reopen"))] })); })));
  // An answer stays in process until what it started has come back.
  boardState.signing = v.signing_in || [];
  const following = v.following || [];          // board.view decides, so nd board show lists the same
  if (v.day === v.today) col.appendChild(chalkSection("In process", v.in_process.length + following.length, true, (b) => {
    // A sign-in under way first, its button right after its words where it cannot be missed.
    following.sort((a, c) => Number(screenOpen(c)) - Number(screenOpen(a)));
    following.forEach((it) => { const on = screenOpen(it); let wrap = null;
      wrap = itemRow(it, { cls: on ? "signing" : "", meta: [el("span", "ans " + it.answer, it.answer), on ? el("span", "ctrail live", "signing in · watch it there") : null, (on && askerChip(it)) || sessionChip(it), afterLine(it)],
        acts: [on ? screenBtn(it, "primary") : null, on ? screenDoneBtn(it) : null, btn("Chat", "", () => chatBox(it, wrap, "chat", true))] }); b.appendChild(wrap); });
    v.in_process.forEach((it) => { let wrap = null;
      wrap = itemRow(it, { meta: [askerChip(it) || sessionChip(it), afterLine(it)], acts: [screenBtn(it, "tiny"), screenDoneBtn(it), btn("Chat", "", () => chatBox(it, wrap, "chat", true))] }); b.appendChild(wrap); });
    if (!v.in_process.length && !following.length) b.appendChild(el("div", "cempty", "Nothing is in process."));
  }));
  // Work finished in a project but not released: its working branch is ahead of its release branch. Only code is
  // listed; docs, notes, ignore files and design sources waiting (releases.is_docs) show on the project's card
  // instead, and with no code waiting anywhere the section is not drawn.
  const codeRel = (v.unreleased || []).filter((r) => r.kind === "code");
  if (v.day === v.today && codeRel.length) col.appendChild(chalkSection("Not released yet", codeRel.length, true, (b) => {
    codeRel.forEach((r) => {
      const at = r.code_oldest_at || r.oldest_at, n = r.code || r.count;
      const age = at ? ago(new Date(at * 1000).toISOString()) : ""; const meta = el("span", "ctrail" + (at && Date.now() / 1000 - at > 86400 ? " warn" : ""), "waiting " + age);
      meta.title = "Newest: " + (r.code_latest || r.latest || []).join(" · ") + (r.unpushed ? " · " + r.unpushed + " not pushed yet" : "");
      b.appendChild(boardRow({ text: r.project + ": " + n + (n === 1 ? " change" : " changes") + " on " + r.working + ", not in " + r.release,
        meta: [meta, r.docs ? el("span", "ctrail", "+ " + r.docs + " docs") : null, r.unpushed ? el("span", "ctrail", r.unpushed + " not pushed") : null],
        acts: [r.session_id ? btn("Open its session", "tiny", () => interact(r.session_id)) : null] })); });
    b.appendChild(el("div", "cmeta", "Read from each project's own git (govkit.json names its branches). Docs, notes, ignore files and design sources are not listed here: each project's card under Projects shows them. Release is the project's merge into its release branch."));
  }));
  // Done: every project's finished lines over a day or a span of days (board.done_lines), filtered by project.
  const dr = v.done_range || { lines: v.done, projects: [], from: v.today, to: v.today };
  const proj = dr.projects.includes(boardState.doneProject) ? boardState.doneProject : "";
  const doneLines = dr.lines.filter((it) => !proj || it.project === proj);
  col.appendChild(chalkSection("Done", doneLines.length, true, (b) => {
    const pills = el("div", "cpills");
    const span = (from, to) => { boardState.done = from === v.today && to === v.today ? null : { from, to }; loadBoard(); };
    const isSpan = (from, to) => dr.from === from && dr.to === to;
    [["today", 0, 0], ["yesterday", 1, 1], ["last 7 days", 6, 0], ["last 30 days", 29, 0]].forEach(([label, a, z]) => {
      const from = dayShift(v.today, -a), to = dayShift(v.today, -z);
      const x = btn(label, "cpill", () => span(from, to)); x.setAttribute("aria-pressed", String(isSpan(from, to))); pills.appendChild(x); });
    const pick = el("input", "cdate"); pick.type = "date"; pick.max = v.today; pick.title = "Pick a day";
    if (dr.from === dr.to && dr.from !== v.today && dr.from !== dayShift(v.today, -1)) pick.value = dr.from;
    pick.addEventListener("change", () => { if (pick.value) span(pick.value, pick.value); }); pills.appendChild(pick);
    const sel = el("select", "cproj"); sel.title = "Only one project's lines";
    [["", "all projects"]].concat(dr.projects.map((p) => [p, p])).forEach(([val, label]) => { const o = el("option", "", label); o.value = val; o.selected = val === proj; sel.appendChild(o); });
    sel.addEventListener("change", () => { boardState.doneProject = sel.value; boardState.key = ""; refreshBoard(); }); pills.appendChild(sel);
    const p2 = btn("answered today · " + v.answered.length, "cpill", () => { boardState.answered = !boardState.answered; boardState.key = ""; refreshBoard(); }); p2.setAttribute("aria-pressed", String(boardState.answered));
    pills.appendChild(p2); b.appendChild(pills);
    if (boardState.answered) v.answered.forEach((it) => b.appendChild(itemRow(it, { cls: "dim", meta: [el("span", "ans " + it.answer, it.answer), afterLine(it)],
      acts: [btn("Bring back", "", () => pressItem(it.id, "reopen"))] })));
    let lastDay = null; const several = dr.from !== dr.to;
    doneLines.forEach((it) => {
      if (several && it.day !== lastDay) { lastDay = it.day; b.appendChild(el("div", "cday", dayLabel(it.day, v.today))); }
      b.appendChild(itemRow(it, { cls: "done", meta: [el("span", "wstag cproject", it.project), afterLine(it)] })); });
    if (!doneLines.length) b.appendChild(el("div", "cempty", "Nothing finished " + (several ? "in these days" : dr.from === v.today ? "yet today" : "on " + dayLabel(dr.from, v.today)) + (proj ? " in " + proj : "") + "."));
  }));
  if (v.draft) col.appendChild(chalkSection("Draft of the day", "·", true, (b) => b.appendChild(md(v.draft.text))));
  if (v.rules.length) col.appendChild(chalkSection("Rules agreed", v.rules.length, false, (b) => v.rules.forEach((r) => b.appendChild(boardRow({ text: r.text })))));
  // sticky notes: answers, never decisions
  const stack = el("div", "notes"); v.notes.forEach((it, i) => { const n = el("div", "sticky"); n.style.setProperty("--tilt", (i % 2 ? 1.2 : -1.6) + "deg");
    n.appendChild(md(it.summary + (it.detail ? "\n\n" + it.detail : "")));
    const w = el("div"); const r = el("div", "crow"); r.appendChild(btn("Dismiss", "", () => pressItem(it.id, "dismiss"))); r.appendChild(btn("Reply", "", () => chatBox(it, w, "reply")));
    n.appendChild(r); n.appendChild(w); stack.appendChild(n); });
  if (v.notes.length) side.appendChild(stack);
  side.appendChild(el("div", "ncount", v.notes.length + (v.notes.length === 1 ? " note" : " notes")));
  // Panels in reading order; the CSS columns then stack each one directly under the one above it.
  const RANK = ["waiting-on-you", "in-process", "you-said-you-d-do", "waiting-on-others", "not-released-yet", "in-your-projects-registers", "done-today", "done", "parked", "draft-of-the-day", "rules-agreed"];
  const rank = (n) => { const m = /\bs-([a-z-]+)/.exec(n.className || ""); const i = m ? RANK.indexOf(m[1]) : -1; return i < 0 ? RANK.length : i; };
  [...col.children].sort((a, b) => rank(a) - rank(b)).forEach((n) => col.appendChild(n));
  main.appendChild(chalk);
}

// ---- govkit decision registers (one GitHub issue per project) -----------------
// Read only here: an answer goes to the project's own session (or the chief), which records it in
// the register, so the register stays the record.
function registerSection(rg) {
  const n = rg.open + rg.actions;
  const refresh = btn("refresh", "more", async (e) => { e.preventDefault(); try { boardState.regs = await api("/api/registers?fresh=1&ws=" + wsVal()); boardState.key = ""; refreshBoard(); } catch (x) { toast(x.message, true); } });
  refresh.title = "Read the registers from GitHub again (they are read every ten minutes)";
  return chalkSection("In your projects' registers", n, n > 0, (b) => {
    const quiet = [];
    rg.registers.forEach((r) => {
      // A register with nothing open is one name in the closing line, not a block of its own.
      if (!r.decisions.length && !r.actions.length && !r.error) return quiet.push(r);
      const head = el("div", "rghead"); head.appendChild(el("span", "rgname", r.project));
      const a = el("a", "rglink", r.repo + " #" + r.issue); a.title = r.repo + " #" + r.issue; if (r.url) { a.href = r.url; a.target = "_blank"; a.rel = "noopener noreferrer"; } head.appendChild(a);
      if (r.workspace_id) head.appendChild(wsTag(r.workspace_id)); b.appendChild(head);
      if (r.error) b.appendChild(el("div", "cmeta", r.error));
      r.decisions.forEach((d) => { const wrap = el("div", "citem"); const qt = el("span"); mdInline(d.question, qt);
        let rc = null; if (d.recommendation) { rc = el("div", "rgrec"); mdInline("Recommended: " + d.recommendation, rc); }
        wrap.appendChild(boardRow({ cls: "rg", lead: el("span", "rgid", d.id), text: qt, meta: [d.decide_by ? el("span", "cmeta", "by " + d.decide_by) : null, rc],
          acts: [btn("Chat", "", () => registerBox(r, d.id, "chat", wrap)), btn("Decide", "", () => registerBox(r, d.id, "decision", wrap, d.recommendation))] }));
        b.appendChild(wrap); });
      r.actions.forEach((x) => { const wrap = el("div", "citem"); const at = el("span"); mdInline(x.action, at);
        wrap.appendChild(boardRow({ cls: "rg", lead: el("span", "rgid", "you · " + x.num), text: at, meta: [x.blocks ? el("span", "cmeta", "blocks: " + x.blocks) : null],
          acts: [btn("Chat", "", () => registerBox(r, x.num, "chat", wrap)), btn("Done", "", () => registerBox(r, x.num, "action", wrap))] }));
        b.appendChild(wrap); });
    });
    if (quiet.length) { const q = el("div", "cempty rgquiet", "Nothing open: ");
      quiet.forEach((r, i) => { const a = el("a", "", r.project); if (r.url) { a.href = r.url; a.target = "_blank"; a.rel = "noopener noreferrer"; } a.title = r.repo + " #" + r.issue; q.appendChild(a); if (i < quiet.length - 1) q.appendChild(document.createTextNode(", ")); });
      b.appendChild(q); }
    b.appendChild(el("div", "cmeta", "Read from GitHub " + (rg.read_at ? ago(new Date(rg.read_at * 1000).toISOString()) : "not yet") + ". Chat, Decide and Done go to the project's session: it answers on your whiteboard and records changes in the register."));
  }, refresh);
}
// kind: "decision" (Decide), "action" (Done) or "chat" (a question or a change: the session answers
// on the whiteboard and edits the register row if the item changes).
function registerBox(r, item, kind, wrap, rec) {
  const open = wrap.querySelector(".inline"); if (open) { const same = open.dataset.kind === kind; open.remove(); if (same) return; }
  const box = el("div", "inline col"); box.dataset.kind = kind; const t = el("textarea", "msg"); t.maxLength = 4000;
  t.placeholder = kind === "decision" ? "your decision" : kind === "chat" ? "a question about this, or the change you want — the project's session answers on your whiteboard" : "anything to add (optional)"; box.appendChild(t);
  const row = el("div", "crow"); const needs = kind !== "action";
  const send = async (text) => { try { const x = await post("/api/registers", { repo: r.repo, issue: r.issue, item, kind, text });
      box.remove(); toast(kind === "chat" ? "Sent to " + x.to + ". Its answer comes to your whiteboard." : "Sent to " + x.to + ", which records it in the register."); const sent = el("div", "cmeta rgsent", kind === "chat" ? "Sent to " + x.to + ". Its answer comes to your whiteboard. " : "Sent to " + x.to + ", which records it in the register. ");
      if (x.session_id) sent.appendChild(btn("open its session", "more", () => interact(x.session_id))); wrap.appendChild(sent); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
  row.appendChild(btn("Cancel", "", () => box.remove()));
  if (kind === "decision" && rec) row.appendChild(btn("Take the recommendation", "", () => send("Take the recommendation: " + rec)));
  row.appendChild(btn(kind === "decision" ? "Send decision" : kind === "chat" ? "Send" : "Mark done", "primary", () => { if (needs && !t.value.trim()) return toast(kind === "chat" ? "Write your question or the change you want." : "Write your decision.", true); send(t.value); }));
  t.addEventListener("keydown", (e) => { if (kind === "chat" && e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); row.lastChild.click(); } });
  box.appendChild(row); wrap.appendChild(box); t.focus();
}

// ---- the clock: switches, routines, night shift ----------------------------
function drawSwitches() {
  const sw = $("switches"); sw.textContent = ""; const st = (state.shell && state.shell.switches) || null;
  const night = el("button", "switch" + (st && st.night ? " on" : ""), "Night");
  night.appendChild(el("span", "state", st ? (st.night ? "on" : "off") + (st.night_mode === "auto" ? " · auto" : "") : DASH));
  night.title = st ? (st.night_mode === "auto" ? "Automatic: on from " + st.night_start + " to " + st.night_end + ". Click to change." : "Set by hand. Click to change.") : "";
  night.addEventListener("click", () => {
    if (sw.querySelector(".tpick")) return sw.querySelector(".tpick").remove();
    const box = el("span", "tpick"); [["auto", "Auto"], ["on", "On now"], ["off", "Off now"]].forEach(([k, t]) => {
      const b = btn(t, "tiny" + (st && st.night_mode === k ? " primary" : ""), async () => { try { await post("/api/clock", { night_mode: k }); box.remove(); await poll(); } catch (e) { toast(e.message, true); } }); box.appendChild(b); });
    sw.appendChild(box); });
  const afk = el("button", "switch" + (st && st.afk ? " on" : ""), "AFK"); afk.appendChild(el("span", "state", st ? (st.afk ? "on" : "off") : DASH));
  afk.title = "Away from the computer: sessions are told not to wait on you, and anything stuck at a prompt gets a note on the whiteboard.";
  afk.addEventListener("click", async () => { try { await post("/api/clock", { afk: st && st.afk ? "0" : "1" }); await poll();
    toast(st && st.afk ? "Welcome back. Sessions hear it at their next prompt." : "AFK on. Sessions hear it at their next prompt."); } catch (e) { toast(e.message, true); } });
  sw.appendChild(night); sw.appendChild(afk);
}
function untilText(epoch) { return epoch ? new Date(epoch * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }) : DASH; }
function timedCard(r) {
  const c = el("div", "scard"); c.dataset.search = (r.name + " " + (r.target || "")).toLowerCase();
  const top = el("div", "ctop"); top.appendChild(el("span", "tag", "#claude")); top.appendChild(el("span", "tag white", "on a timer"));
  const cd = el("span", "cmeta right"); top.appendChild(cd); c.appendChild(top);
  const tickDown = () => { const s = r.next_due - Date.now() / 1000; cd.textContent = s > 0 ? "in " + until(r.next_due) : "starting"; };
  tickDown(); const iv = setInterval(() => { if (!cd.isConnected) clearInterval(iv); else tickDown(); }, 1000);
  c.appendChild(el("div", "ctitle", r.name));
  c.appendChild(el("div", "cline", "opens in " + (r.target || "").replace(/\/$/, "").split("/").pop() + " · " + startsOn(r)));
  c.appendChild(chipRow([btn("Start now", "primary", () => act(() => post("/api/jobs/" + r.id, { action: "run" }), "Starting now.")),
    btn("Cancel", "", async () => { if (await confirmBox("Cancel the timed session “" + r.name + "”?", "Cancel it", true)) act(() => post("/api/jobs/" + r.id, { action: "delete" }), "Cancelled."); }),
    btn("Prompt", "", () => { const m = modal("Prompt", "small"); m.body.appendChild(el("pre", "ptext", r.text || "(no prompt: the session opens and waits)")); m.foot.appendChild(btn("Close", "", () => m.close())); })]));
  return c;
}
const HEALTH_CLASS = { healthy: "idle", running: "working", failed: "bad", late: "bad", waiting: "", manual: "", paused: "", queued: "", unknown: "" };
async function drawRoutines(holder) {
  let o; try { o = await api("/api/clock"); } catch (e) { holder.textContent = e.message; return; }
  holder.textContent = "";
  const night = el("div", "chalk nightpanel"); const col = el("div", "ccol"); night.appendChild(col);
  col.appendChild(el("div", "chead", "Night shift"));
  const sw = o.switches; col.appendChild(el("div", "cmeta", (sw.night ? "NIGHT is on now. " : "NIGHT is off now. ") + (sw.night_mode === "auto" ? "It runs from " + sw.night_start + " to " + sw.night_end + "." : "Set by hand.")
    + " Budget: " + o.settings.night_budget + "% of the weekly limit a night. One task at a time; pushing, deploying and sending are blocked."));
  const every = o.routines.filter((r) => r.night_ok && r.enabled);
  col.appendChild(chalkSection("Every night", every.length, true, (b) => { every.forEach((r) => b.appendChild(boardRow({ text: r.name, meta: [el("span", "cmeta", r.schedule)] })));
    if (!every.length) b.appendChild(el("div", "cempty", "Nothing runs every night.")); }));
  const queued = o.night.filter((r) => r.health === "queued");
  col.appendChild(chalkSection("Lined up for coming nights", queued.length, true, (b) => {
    queued.forEach((r) => b.appendChild(boardRow({ text: r.name, meta: [el("span", "cmeta", (r.target || "").split("/").pop() + " · from " + r.created_by),
        r.refused ? el("span", "cmeta pwarn", r.refused + " It tries again after the others.") : null].filter(Boolean),
      acts: [r.system ? null : btn("Remove", "", () => act(() => post("/api/jobs/" + r.id, { action: "delete" }), "Removed from the night queue."))] })));
    if (!queued.length) b.appendChild(el("div", "cempty", "Nothing queued."));
    b.appendChild(btn("Add a night task", "tiny", () => newRoutine("night")));
  }));
  const done = o.night.filter((r) => r.health !== "queued" && r.health !== "paused");   // paused: unticked, never run
  if (done.length) col.appendChild(chalkSection("Last nights", done.length, false, (b) => done.forEach((r) => b.appendChild(boardRow({ text: r.name + ": " + r.result, meta: [el("span", "pill " + (HEALTH_CLASS[r.health] || ""), r.health)],
    acts: [r.session_id ? btn("Open", "tiny", () => interact(r.session_id)) : null] })))));
  if (o.night_note) col.appendChild(el("div", "bnote", o.night_note));
  holder.appendChild(night);
  const banner = el("div", "rbanner" + (o.bad.length ? " bad" : "")); banner.appendChild(el("span", "", o.healthy + " of " + o.total + " routines healthy"));
  if (o.bad.length) banner.appendChild(el("span", "right cmeta", o.bad.join(", ") + " need" + (o.bad.length === 1 ? "s" : "") + " a look"));
  holder.appendChild(banner);
  const head = el("div", "heading"); const l = el("span", "label", "Routines"); l.appendChild(el("span", "n", String(o.total))); head.appendChild(l);
  head.appendChild(btn("New routine", "primary right", () => newRoutine())); holder.appendChild(head);
  const grid = el("div", "rgrid");
  o.routines.filter((r) => !(r.kind === "launch" && r.sched === "once")).forEach((r) => {
    const c = el("div", "rcard"); const top = el("div", "ctop"); top.appendChild(el("span", "pill " + (HEALTH_CLASS[r.health] || ""), r.health)); top.appendChild(el("span", "rname", r.name)); c.appendChild(top);
    const chips = el("div", "cpills"); chips.appendChild(el("span", "wstag none", r.schedule)); chips.appendChild(el("span", "wstag none", (r.system === "news" ? "web search brief" : { desk: "desk call", launch: "starts a session", command: "command", night: "night" }[r.kind])));
    if (r.night_ok) chips.appendChild(el("span", "wstag none", "runs at night")); if (r.system) chips.appendChild(el("span", "wstag none", "kept by Nightdesk")); c.appendChild(chips);
    c.appendChild(el("div", "rresult" + (r.health === "failed" || r.health === "late" ? " bad" : ""), r.result));
    c.appendChild(el("div", "cmeta", (r.last_ran ? "ran " + ago(new Date(r.last_ran * 1000).toISOString()) : "never ran") + (r.next_due && r.enabled ? " · next " + untilText(r.next_due) : "")));
    const row = el("div", "crow"); row.appendChild(btn("Run now", "", () => act(() => post("/api/jobs/" + r.id, { action: "run" }), "Ran it. See the card for the result.")));
    row.appendChild(btn(r.enabled ? "Pause" : "Resume", "", () => act(() => post("/api/jobs/" + r.id, { action: r.enabled ? "pause" : "resume" }))));
    if (!r.system) row.appendChild(btn("Delete", "danger", async () => { if (await confirmBox("Delete the routine " + r.name + "?", "Delete", true)) act(() => post("/api/jobs/" + r.id, { action: "delete" }), "Deleted."); }));
    c.appendChild(row); grid.appendChild(c); });
  if (!o.routines.length) grid.appendChild(el("div", "empty", "No routines yet."));
  holder.appendChild(grid);
}
async function newRoutine(kind) {
  let opts; try { opts = await api("/api/options?ws=" + wsVal()); } catch (e) { return toast(e.message, true); }
  const desks = ((state.shell && state.shell.office) || []).map((d) => d.name);
  const m = modal(kind === "night" ? "Night task" : "New routine", "narrow"); const f = { kind: kind || "desk", sched: kind === "night" ? "night" : "daily", days: new Set() };
  const label = (t) => { const x = el("div", "label flabel", t); m.body.appendChild(x); return x; };
  const chips = (items, key, after) => { const row = el("div", "picker"); const draw = () => { row.textContent = ""; items.forEach(([v, t]) => { const c = el("button", "pchip", t);
      c.setAttribute("aria-pressed", String(f[key] === v)); c.addEventListener("click", () => { f[key] = v; draw(); if (after) after(); }); row.appendChild(c); }); }; draw(); return row; };
  const name = el("input", "finput"); name.placeholder = kind === "night" ? "a short name, like Fix broken links" : "a short name, like Industry news"; name.maxLength = 80;
  const desk = el("select", "finput"); desks.forEach((d) => { const o = el("option", "", d); o.value = d; desk.appendChild(o); });
  const folder = el("input", "finput"); folder.value = (opts.folders[0] && opts.folders[0].cwd) || ""; folder.spellcheck = false;
  const folderChips = el("div", "picker"); opts.folders.slice(0, 10).forEach((x) => { const c = el("button", "pchip", x.project); c.title = x.cwd; c.addEventListener("click", () => { folder.value = x.cwd; }); folderChips.appendChild(c); });
  const text = el("textarea", "msg"); const cmd = el("input", "finput"); cmd.placeholder = "a shell command, like ~/bin/backup.sh"; cmd.spellcheck = false;
  const at = el("input", "finput short"); at.type = "time"; at.value = "07:30"; const every = el("input", "finput short"); every.type = "number"; every.min = 5; every.value = 60;
  const nightOk = el("input"); nightOk.type = "checkbox";
  const body = el("div", "rform");
  const draw = () => { body.textContent = "";
    const add = (t, n) => { body.appendChild(el("div", "label flabel", t)); body.appendChild(n); };
    add("Name", name);
    if (f.kind === "desk") { add("Desk", desks.length ? desk : el("div", "cmeta", "No desks yet.")); text.placeholder = "the first line it is called in with, like: Check today's healthcare RCM news and put the 3 that matter on the board as one note."; add("It is called in with", text); }
    if (f.kind === "launch" || f.kind === "night") { add("Folder", folderChips); body.appendChild(folder); text.placeholder = f.kind === "night" ? "what the task should do overnight, as clearly as you would brief someone" : "what the session should do first"; add("Prompt", text); }
    if (f.kind === "command") add("Command", cmd);
    if (f.kind !== "night") {
      add("When", chips([["daily", "Daily"], ["every", "Every"], ["manual", "Only when I press Run"]], "sched", draw));
      if (f.sched === "daily") { body.appendChild(at); const dr = el("div", "picker");
        ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].forEach((d) => { const c = el("button", "pchip", d); c.setAttribute("aria-pressed", String(f.days.has(d)));
          c.addEventListener("click", () => { f.days.has(d) ? f.days.delete(d) : f.days.add(d); c.setAttribute("aria-pressed", String(f.days.has(d))); }); dr.appendChild(c); });
        body.appendChild(dr); body.appendChild(el("div", "cmeta", "No day picked means every day.")); }
      if (f.sched === "every") { const w = el("div", "picker"); w.appendChild(every); w.appendChild(el("span", "cmeta", "minutes")); body.appendChild(w); }
      const nl = el("label", "brow"); nl.appendChild(nightOk); nl.appendChild(el("span", "", "May run while NIGHT is on")); body.appendChild(nl);
    } else body.appendChild(el("p", "cmeta", "It runs once, during the next night, after anything queued before it, within the budget. Pushing, deploying and sending are blocked. The morning report tells you how it went."));
  };
  if (!kind) { label("Kind"); m.body.appendChild(chips([["desk", "Call a desk"], ["launch", "Start a session"], ["command", "Run a command"], ["night", "Night task"]], "kind", () => { if (f.kind === "night") f.sched = "night"; else if (f.sched === "night") f.sched = "daily"; draw(); })); }
  m.body.appendChild(body); draw();
  m.foot.appendChild(btn("Cancel", "", () => m.close()));
  m.foot.appendChild(btn(f.kind === "night" ? "Queue it" : "Save", "primary", async () => {
    const b = { name: name.value, kind: f.kind, sched: f.kind === "night" ? "night" : f.sched, night_ok: nightOk.checked,
      target: f.kind === "desk" ? desk.value : f.kind === "command" ? cmd.value : folder.value.trim(), text: text.value,
      at_time: at.value, days: [...f.days].join(","), every_min: Number(every.value) };
    try { await post("/api/jobs", b); m.close(); toast(f.kind === "night" ? "Queued for the night shift." : "Saved."); await poll(); boardState.key = ""; refreshBoard(); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } }));
  name.focus();
}
function clockAdmin(body) {
  body.textContent = ""; body.appendChild(el("p", "ftext", "When NIGHT is on, queued night work runs and routines that are not allowed at night wait. The morning report is asked for when the night ends. Autopilot: Nightdesk watches every session all the time, at no cost, and wakes the chief only when something changed, no more often than the gap below, within its hours, while the chief is idle and the weekly limit is under the ceiling. A checkpoint asks a session for a handoff note and compacts it when its context reaches the level below (0 turns this off)."));
  api("/api/clock").then((o) => {
    const fields = [["night_start", "Night starts", "time"], ["night_end", "Night ends (and the morning report)", "time"], ["night_budget", "Night budget, % of the weekly limit", "number"],
      ["autopilot_start", "Autopilot from", "time"], ["autopilot_end", "Autopilot until", "time"], ["autopilot_gap", "Autopilot: minutes between wakes", "number"],
      ["autopilot_ceiling", "Autopilot rests at weekly limit %", "number"], ["checkpoint_pct", "Checkpoint at context %", "number"]];
    fields.forEach(([k, t, type]) => { const row = el("div", "wsrow"); row.appendChild(el("span", "ftitle cl", t)); const i = el("input", "finput short"); i.type = type; i.value = o.settings[k];
      if (type === "number") { i.min = k === "autopilot_gap" ? 5 : 0; i.max = k === "autopilot_gap" ? 240 : 100; }
      i.addEventListener("change", async () => { try { await post("/api/clock", { [k]: i.value }); toast("Saved."); poll(); } catch (e) { toast(e.message, true); i.value = o.settings[k]; } });
      row.appendChild(i); body.appendChild(row); });
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}

// ---- plugins -----------------------------------------------------------------
// Claude Code installs them (`claude plugin ...`); this window only asks it to.
// Plugins that apply to the session, are on, and still need their own setup in its project.
function pendingSetups(d) {
  return (d.installed || []).filter((p) => p.applies && p.enabled && p.setup && !p.setup.done);
}
const SCOPE_TEXT = { local: "this project, this machine", project: "this project, saved in its repo", user: "every session" };
function pluginsWindow(sess) {
  const m = modal("Plugins · " + titleOf(sess), "narrow");
  let scope = "local", q = "", data = null;
  const body = el("div"); m.body.appendChild(body);
  const reloadBtn = btn("Load into this session", "", async () => {
    try { const r = await post("/api/plugins", { action: "reload", sid: sess.session_id }); toast(r.message + " New plugins are loaded."); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
  reloadBtn.title = "Types /reload-plugins into this session, only if it is idle with nothing typed. Otherwise restart it.";
  m.foot.appendChild(btn("Close", "", () => m.close())); m.foot.appendChild(reloadBtn);
  const doIt = async (action, plugin, sc, b) => {
    if (action === "uninstall" && !(await confirmBox("Uninstall " + plugin + " (" + SCOPE_TEXT[sc] + ")?", "Uninstall", true))) return;
    if (b) { b.disabled = true; b.textContent = action === "install" ? "installing…" : "working…"; }
    try { const r = await post("/api/plugins", { action, plugin, scope: sc, sid: sess.session_id }); toast(r.message + (action === "install" ? " Load it into the session to use it." : "")); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); }
    load(true);
  };
  const state_ = (p) => p.installed ? el("span", "pill " + (p.installed.enabled ? "live" : "ended"), (p.installed.enabled ? "on · " : "off · ") + SCOPE_TEXT[p.installed.scope]) : null;
  // Installed is not the same as set up: some plugins also need their own setup in each project.
  const setupButton = (id, st) => {
    const b = btn("Set up " + id.split("@")[0] + " here · " + st.command, "tiny primary", async () => {
      try { const x = await post("/api/plugins", { action: "setup", plugin: id, sid: sess.session_id }); toast(x.message); m.close(); }
      catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
    b.title = "Types " + st.command + " into this session. It asks its own questions there."; return b;
  };
  const setupRow = (id, st, installed) => {
    if (!st || !installed) return null;
    const r = el("div", "plsetup");
    if (st.done) { r.appendChild(el("span", "pill live", "set up in this project")); r.title = st.marker + " is in " + st.root; return r; }
    r.classList.add("todo"); r.appendChild(el("span", "pill waiting", "not set up in this project")); r.appendChild(setupButton(id, st)); return r;
  };
  async function load(fresh) {
    try { data = await api("/api/plugins?sid=" + sess.session_id + "&q=" + encodeURIComponent(q) + (fresh ? "&fresh=1" : "")); } catch (e) { body.textContent = e.message; return; }
    draw();
  }
  function draw() {
    body.textContent = "";
    const todo = pendingSetups(data);
    if (todo.length) { const ban = el("div", "plban"); ban.appendChild(el("div", "qhead", todo.length === 1 ? "1 plugin is not set up in this project" : todo.length + " plugins are not set up in this project"));
      ban.appendChild(el("div", "ftext", "Installed means its code loads in every session. It does nothing here until its own setup has run in this project: " + todo.map((t) => t.id.split("@")[0] + " (" + t.setup.command + ")").join(", ") + "."));
      todo.forEach((t) => ban.appendChild(setupButton(t.id, t.setup))); body.appendChild(ban); }
    const sc = el("div", "wsrow"); sc.appendChild(el("span", "ftitle cl", "Install for"));
    const chips = el("div", "swatches"); data.scopes.forEach((k) => chips.appendChild(btn(SCOPE_TEXT[k], "tiny" + (scope === k ? " primary" : ""), () => { scope = k; draw(); })));
    sc.appendChild(chips); body.appendChild(sc);
    if (!data.cwd) body.appendChild(el("p", "ftext", "This session has no project folder, so only “every session” applies."));
    if (data.suggested.length) { body.appendChild(el("div", "label", "Suggested"));
      data.suggested.forEach((p) => { const r = el("div", "plrow sugg" + (p.installed && p.setup && !p.setup.done ? " needs" : "")); const t = el("div", "pltext"); t.appendChild(el("div", "plname", p.title || p.id)); t.appendChild(el("div", "cmeta", p.why)); r.appendChild(t);
        const st = state_(p); if (st) r.appendChild(st);
        else { const want = data.cwd ? scope : "user"; const b = btn("Install · " + SCOPE_TEXT[want], "tiny primary"); b.addEventListener("click", () => doIt("install", p.id, want, b)); r.appendChild(b); }
        body.appendChild(r); const su = setupRow(p.id, p.setup, p.installed); if (su) r.after(su); }); }
    body.appendChild(el("div", "label", "Installed"));
    const mine = data.installed.filter((p) => p.applies && !p.id.endsWith("@builtin"));
    if (!mine.length) body.appendChild(el("div", "cempty", "No plugins apply to this session yet."));
    mine.forEach((p) => { const r = el("div", "plrow" + (p.setup && !p.setup.done && p.enabled ? " needs" : "")); const t = el("div", "pltext"); t.appendChild(el("div", "plname", p.id)); t.appendChild(el("div", "cmeta", (p.version || "") + " · " + SCOPE_TEXT[p.scope])); r.appendChild(t);
      r.appendChild(btn(p.enabled ? "on" : "off", "tiny" + (p.enabled ? " primary" : ""), (e) => doIt(p.enabled ? "disable" : "enable", p.id, p.scope, e.target)));
      r.appendChild(btn("Uninstall", "tiny danger", () => doIt("uninstall", p.id, p.scope))); body.appendChild(r);
      const su = setupRow(p.id, p.setup, p); if (su) body.appendChild(su); });
    body.appendChild(el("div", "label", "Find in the marketplaces (" + data.catalog_size.toLocaleString() + " plugins)"));
    const f = el("input", "finput"); f.placeholder = "search by name or what it does"; f.value = q; body.appendChild(f);
    let t; f.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { q = f.value; load(); }, 300); });
    if (q) { if (!data.results.length) body.appendChild(el("div", "cempty", "Nothing matches."));
      data.results.forEach((p) => { const r = el("div", "plrow"); const tx = el("div", "pltext"); tx.appendChild(el("div", "plname", p.id)); tx.appendChild(el("div", "cmeta", p.description + (p.installs ? " · " + p.installs.toLocaleString() + " installs" : ""))); r.appendChild(tx);
        const st = state_(p); if (st) r.appendChild(st); else { const want = data.cwd ? scope : "user"; const b = btn("Install", "tiny"); b.title = "Install for " + SCOPE_TEXT[want]; b.addEventListener("click", () => doIt("install", p.id, want, b)); r.appendChild(b); }
        body.appendChild(r); }); }
    body.appendChild(el("p", "ftext", "Plugins run code inside your sessions (skills, hooks, servers). Install only ones you trust. A new plugin loads after “Load into this session” or a restart."));
    if (document.activeElement !== f && q) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
  }
  load();
}
// ---- questions a session is waiting on ------------------------------------
// The dialog is read from the session's own screen. Each press sends one key, and the server
// refuses it if the screen no longer shows the question shown here.
const PROMPT_KEYS = [["↑", "Up"], ["↓", "Down"], ["←", "Left"], ["→", "Right"], ["Enter", "Enter"], ["Esc", "Escape"]];
const QUESTION_TABS = /^\s*Ask\s{2,}.+\s{2,}Submit\s*$/;
function isMultiQuestion(p) { const first = (p.text || "").split("\n").find((l) => l.trim()); return p.kind === "dialog" && !!first && QUESTION_TABS.test(first); }
// A multiple-choice question (tabs and a Submit step) is answered as a form: Nightdesk reads its
// questions from the screen, then fills them in and submits, checking the screen at each step.
function questionForm(sid, p, form, done) {
  const f = el("div", "qform");
  const picks = form.map(() => ({ choices: new Set(), other: "" }));
  form.forEach((q, i) => {
    const sec = el("div", "qfq"); sec.appendChild(el("div", "qfh", q.header)); sec.appendChild(el("div", "qft", q.question));
    const name = "q" + sid.slice(0, 8) + "-" + i;
    q.options.forEach((o) => { const row = el("label", "qfo"); const inp = el("input"); inp.type = q.multiSelect ? "checkbox" : "radio"; inp.name = name;
      inp.addEventListener("change", () => { if (q.multiSelect) { if (inp.checked) picks[i].choices.add(o.label); else picks[i].choices.delete(o.label); }
        else { picks[i].choices = new Set([o.label]); picks[i].other = ""; if (otherText) otherText.value = ""; } });
      row.appendChild(inp); const t = el("span"); t.appendChild(el("span", "qfl", o.label)); if (o.description) t.appendChild(el("span", "qfd", o.description)); row.appendChild(t); sec.appendChild(row); });
    let otherText = null;
    if (!q.multiSelect) { const row = el("label", "qfo"); const inp = el("input"); inp.type = "radio"; inp.name = name; otherText = el("input", "finput"); otherText.placeholder = "something else: type your own answer";
      const pickOther = () => { inp.checked = true; picks[i].choices = new Set(); picks[i].other = otherText.value; };
      inp.addEventListener("change", pickOther); otherText.addEventListener("input", pickOther); otherText.addEventListener("focus", pickOther);
      row.appendChild(inp); row.appendChild(otherText); sec.appendChild(row); }
    else sec.appendChild(el("div", "qfd", "Choose any number."));
    f.appendChild(sec);
  });
  const go = btn("Submit answers", "primary", async () => {
    const answers = picks.map((x) => ({ choices: [...x.choices], other: x.other.trim() || null }));
    go.disabled = true; go.textContent = "answering…";
    try { const r = await post("/api/sessions/" + sid + "/answer", { seen: p.hash, answers });
      f.textContent = ""; f.appendChild(el("div", "cmeta", "Answered: " + Object.entries(r.submitted).map(([h, v]) => h + ": " + v).join(" · ")));
      if (done) done(); }
    catch (e) { go.disabled = false; go.textContent = "Submit answers"; if (e.message !== "signed out") toast(e.message, true); }
  });
  f.appendChild(go); return f;
}
function promptBlock(sid, p, after, sess) {
  const box = el("div", "qprompt");
  let form = p.form || null, useKeys = false;
  const draw = () => {
    if (isMultiQuestion(p) && !useKeys) {
      box.textContent = ""; box.appendChild(el("div", "qhead", "A question for you"));
      if (form) box.appendChild(questionForm(sid, p, form, () => { if (after) after(); poll(); }));
      else { box.appendChild(el("pre", "qscreen", p.text));
        const open = btn("Answer as a form", "primary", async () => { open.disabled = true; open.textContent = "reading the questions…";
          try { const r = await post("/api/sessions/" + sid + "/question", { seen: p.hash }); form = r.form; p = Object.assign({}, p, { hash: r.hash, text: r.text, form: r.form }); draw(); }
          catch (e) { open.disabled = false; open.textContent = "Answer as a form"; if (e.message !== "signed out") toast(e.message, true); } });
        open.title = "Reads each question by moving between its tabs (no answer changes), then shows them as a form."; box.appendChild(open); }
      const alt = el("div", "qkeys"); alt.appendChild(btn("Use keys instead", "tiny", () => { useKeys = true; draw(); }));
      alt.appendChild(btn("Terminal", "tiny", () => terminal(sess || { session_id: sid }))); box.appendChild(alt); return;
    }
    box.textContent = ""; box.appendChild(el("div", "qhead", p.kind === "blocked" ? "Blocked by auto mode: allow it?"
      : p.kind === "trust" ? "Trust this folder? Claude Code will not start here until you answer." : "Waiting on you"));
    box.appendChild(el("pre", "qscreen", p.text));
    if (p.options.length) { const opts = el("div", "qopts"); p.options.forEach((o) => opts.appendChild(btn(/^\d$/.test(o.key) ? o.key + ". " + o.label : o.label, "qopt", () => press(o.key)))); box.appendChild(opts); }
    const keys = el("div", "qkeys"); if (p.kind !== "blocked" && p.kind !== "trust") PROMPT_KEYS.forEach(([t, k]) => keys.appendChild(btn(t, "tiny", () => press(k))));
    keys.appendChild(btn("Terminal", "tiny", () => terminal(sess || { session_id: sid }))); box.appendChild(keys);
  };
  let busy = false;
  const press = async (key) => {
    if (busy) return; busy = true;
    try { const r = await post("/api/sessions/" + sid + "/keys", { key, seen: p.hash });
      if (r.prompt) { p = r.prompt; draw(); } else { box.textContent = ""; box.appendChild(el("div", "cmeta", "Answered. It carries on.")); } }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); }
    busy = false; if (after) after(); poll();
  };
  draw(); return box;
}

// ---- phase 7: look, celebration, quick chat, notifications ------------------
const T = window.NIGHTDESK_THEME;
function drawSeason() { if (window.Season) window.Season.draw(); }   // season.js
const ZERO_LINES = ["Nothing waits on you.", "The desk is clear.", "Every decision made.", "Clean board. Go outside.", "All answered."];
function celebrate() {
  const line = ZERO_LINES[Math.floor(Math.random() * ZERO_LINES.length)];
  if (document.documentElement.dataset.motion === "off") return toast("Inbox zero. " + line);
  const c = el("div", "celebrate"); c.setAttribute("role", "status");
  const stamp = el("div", "stamp"); const big = el("div", "big"); big.appendChild(document.createTextNode("Inbox ")); big.appendChild(el("b", "", "zero"));
  stamp.appendChild(big); stamp.appendChild(el("div", "small", line)); c.appendChild(stamp);
  const n = document.documentElement.dataset.motion === "lively" ? 90 : 46, colours = ["var(--accent)", "var(--ink)", "var(--wait)", "var(--ok)"];
  for (let i = 0; i < n; i++) { const sp = el("i", "spark"); const a = Math.random() * Math.PI * 2, d = 140 + Math.random() * Math.min(innerWidth, 900) * .45;
    sp.style.cssText = "--dx:" + (Math.cos(a) * d).toFixed(0) + "px;--dy:" + (Math.sin(a) * d * .7).toFixed(0) + "px;--r:" + ((Math.random() - .5) * 720).toFixed(0)
      + "deg;--t:" + (1.1 + Math.random() * 1.3).toFixed(2) + "s;--c:" + colours[i % colours.length]; c.appendChild(sp); }
  document.body.appendChild(c); setTimeout(() => c.remove(), 3600);
}
// The theme is saved on the server so every tab and device starts with it; localStorage is the copy that
// draws the page before this answers. A server that has no choice yet takes this browser's, if it made one.
const LOOK_KEYS = ["theme", "theme_light", "theme_dark", "seasonal", "shuffle_every", "shuffle_hold"];
async function syncLook() {
  let saved; try { saved = await api("/api/look"); } catch (_) { return; }
  const mine = {}; let changed = false;
  LOOK_KEYS.forEach((k) => { const here = localStorage.getItem("nightdesk." + k);
    if (saved[k]) { if (saved[k] !== here) { localStorage.setItem("nightdesk." + k, saved[k]); changed = true; } }
    else if (here) mine[k] = here; });
  if (Object.keys(mine).length) post("/api/look", mine).catch(() => {});
  if (changed) { T.apply(); drawSeason(); const box = document.querySelector("[data-look-admin]"); if (box) lookAdmin(box); }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("app").hidden) syncLook(); });
// One look setting: kept here, drawn at once, saved for every device, and Admin's Look panel redrawn if open.
function setLook(k, v) {
  localStorage.setItem("nightdesk." + k, v); T.apply(); drawSeason();
  if (LOOK_KEYS.includes(k)) post("/api/look", { [k]: v }).catch(() => toast("The theme is set here, but could not be saved for your other devices.", true));
  const box = document.querySelector("[data-look-admin]"); if (box) lookAdmin(box);
}
// The scene in the sky, by name (owner, 2026-12-22): what it is and for how long, or null when none is shown.
function sceneNow() {
  const S = window.Season; if (!S || !S.shown) return null;
  const def = (window.NIGHTDESK_SEASONS || {})[S.shown] || (window.NIGHTDESK_SCENES || {})[S.shown]; if (!def) return null;
  const mode = localStorage.getItem("nightdesk.seasonal") || "on";
  const at = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const how = mode === "shuffle" ? (S.held() === S.shown ? "as you picked, until " : "until ") + at(S.slotEnd(Date.now()))
    : mode === "on" ? "today's season" : "pinned";
  return { id: S.shown, label: def.label, how, mode };
}
// The scene tag on the sky: a caption for a few seconds when a shuffled scene arrives (not with Motion off), and on a
// tap or hover over the sky the name with Keep this one (pins it) or Back to shuffle. Signed in only.
const sceneTag = { prev: "", prevMode: "", timer: null, hover: null, open: false,
  el() { const head = document.querySelector(".masthead"); if (!head) return null;
    let t = head.querySelector(".scenetag");
    if (!t) { t = el("div", "scenetag"); t.setAttribute("role", "status"); head.appendChild(t); }
    return t; },
  fill(withButton) {
    const t = sceneTag.el(), info = sceneNow(); if (!t) return null;
    t.textContent = ""; if (!info) { sceneTag.hide(); return null; }
    t.appendChild(el("b", "", info.label)); t.appendChild(el("span", "", "· " + info.how));
    if (withButton) t.appendChild(info.mode === "shuffle"
      ? btn("Keep this one", "tiny", (e) => { e.stopPropagation(); setLook("seasonal", info.id); sceneTag.show(true); })
      : btn(info.mode === "on" ? "Shuffle scenes" : "Back to shuffle", "tiny", (e) => { e.stopPropagation(); setLook("seasonal", "shuffle"); sceneTag.show(true); }));
    return t; },
  show(open) { if ($("app").hidden) return; const t = sceneTag.fill(open); if (!t) return;
    clearTimeout(sceneTag.timer); sceneTag.open = !!open; t.classList.add("show"); t.classList.toggle("open", !!open);
    if (!open) sceneTag.timer = setTimeout(sceneTag.hide, 4000); },
  hide() { clearTimeout(sceneTag.timer); sceneTag.open = false; const t = document.querySelector(".masthead .scenetag");
    if (t) t.classList.remove("show", "open"); },
  // season.js calls this on every draw: a caption only when shuffling brings a new scene, never on page load.
  // The draw before must have been a shuffled one too: a page load that picks up Shuffle from the server is no arrival.
  drawn(id) { const was = sceneTag.prev, wasShuffle = sceneTag.prevMode === "shuffle", mode = localStorage.getItem("nightdesk.seasonal");
    sceneTag.prev = id; sceneTag.prevMode = mode;
    if (sceneTag.open) return sceneTag.show(true);
    if (was && id && id !== was && wasShuffle && mode === "shuffle" && document.documentElement.dataset.motion !== "off") sceneTag.show(false); },
  init() { const head = document.querySelector(".masthead"); if (!head) return;
    window.NIGHTDESK_ON_SCENE = sceneTag.drawn;
    head.addEventListener("click", (e) => { if (e.target.closest(".scenetag")) return; sceneTag.open ? sceneTag.hide() : sceneTag.show(true); });
    document.addEventListener("click", (e) => { if (sceneTag.open && !e.target.closest(".masthead")) sceneTag.hide(); });
    if (window.matchMedia && matchMedia("(hover: hover)").matches) {
      head.addEventListener("mouseenter", () => { sceneTag.hover = setTimeout(() => sceneTag.show(true), 700); });
      head.addEventListener("mouseleave", () => { clearTimeout(sceneTag.hover); sceneTag.hide(); }); } },
};
sceneTag.init();
function lookAdmin(body) {
  body.dataset.lookAdmin = "1";
  body.textContent = ""; const get = (k, d) => localStorage.getItem("nightdesk." + k) || d;
  const set = (k, v) => setLook(k, v);
  body.appendChild(el("p", "ftext", "The theme and the seasons follow you to every browser you sign in on. Motion is kept in this browser only. A theme is one CSS file in web/static/themes/."));
  const row = (title, node) => { const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", title)); r.appendChild(node); body.appendChild(r); };
  // Dark and light themes, and Auto: the device's light or dark setting picks between a day and a night theme.
  const chosen = get("theme", "noir"), auto = chosen === "auto";
  const swatches = (light, key, on) => { const box = el("div", "swatches"); T.themes.filter((t) => !!t.light === light).forEach((t) => {
    const b = el("button", "btn tiny swatch" + (on === t.id ? " primary" : "")); const i = el("i"); i.style.setProperty("--sw", t.swatch);
    b.appendChild(i); b.appendChild(document.createTextNode(t.label)); b.addEventListener("click", () => set(key, t.id)); box.appendChild(b); }); return box; };
  const mode = el("div", "swatches");
  mode.appendChild(btn("One theme", "tiny" + (auto ? "" : " primary"), () => { if (auto) set("theme", T.current()); }));
  const ab = btn("Auto", "tiny" + (auto ? " primary" : ""), () => { if (!auto) set("theme", "auto"); });
  ab.title = "Follow this device: the day theme when it is set to light, the night theme when it is set to dark."; mode.appendChild(ab);
  row("Theme", mode);
  if (auto) {
    row("By day", swatches(true, "theme_light", get("theme_light", "paper")));
    row("At night", swatches(false, "theme_dark", get("theme_dark", "noir")));
    body.appendChild(el("p", "ftext", "Showing " + T.themes.find((t) => t.id === T.current()).label + " now: this device is set to " + (T.prefersDark() ? "dark." : "light.")));
  } else { row("Dark", swatches(false, "theme", chosen)); row("Light", swatches(true, "theme", chosen)); }
  const motion = el("div", "swatches"); [["off", "Off"], ["subtle", "Subtle"], ["lively", "Lively"]].forEach(([k, t]) =>
    motion.appendChild(btn(t, "tiny" + (document.documentElement.dataset.motion === k ? " primary" : ""), () => set("motion", k))));
  row("Motion", motion);
  const seasonal = get("seasonal", "on"), scenes = window.NIGHTDESK_SCENES || {};
  const today = window.NIGHTDESK_SEASONS[T.season(new Date())] || scenes[T.season(new Date())];   // May 4 and September 8 are scenes
  const seas = el("div", "swatches"); [["on", "Follow the calendar" + (today ? " (" + today.label + ")" : "")], ["shuffle", "Shuffle scenes"], ["off", "Off"]].forEach(([k, t]) =>
    seas.appendChild(btn(t, "tiny" + (seasonal === k ? " primary" : ""), () => set("seasonal", k))));
  const info = sceneNow();
  row("Now showing", el("span", "ftext nowshowing", info ? info.label + " · " + info.how : seasonal === "off" ? "Nothing: seasons are off." : "Nothing."));
  row("Seasons", seas);
  if (seasonal === "shuffle") {
    // A new scene every so often, the same on every device; the newcomer fights the old one for the sky.
    const ev = el("div", "swatches"), every = window.Season ? window.Season.every() : 60;
    [[15, "15 minutes"], [60, "Hourly"], [240, "4 hours"], [1440, "Daily"]].forEach(([m, t]) =>
      ev.appendChild(btn(t, "tiny" + (every === m ? " primary" : ""), () => set("shuffle_every", String(m)))));
    row("New scene every", ev);
    body.appendChild(el("p", "ftext", "Pick a scene below to show it until the next change; shuffling carries on. When the time comes, the next scene attacks and takes the sky"
      + (document.documentElement.dataset.motion === "off" ? " (with Motion off it simply changes)." : ".")));
    body.appendChild(btn("Preview a takeover", "tiny", () => { if (window.Season) window.Season.preview(); setTimeout(() => lookAdmin(body), 7200); }));
  }
  // While shuffling, a pick is held until the next change (`shuffle_hold`) and shuffling carries on (owner, item 490).
  // Otherwise it pins that scene, and the page says so.
  const shuffling = seasonal === "shuffle", shown = window.Season ? window.Season.shown : "";
  const pick = (k) => { if (!shuffling) return set("seasonal", k);
    if (!window.Season) return;
    const v = window.Season.holdFor(k); localStorage.setItem("nightdesk.shuffle_hold", v);
    post("/api/look", { shuffle_hold: v }).catch(() => toast("Shown here, but could not be saved for your other devices.", true));
    window.Season.take(k); lookAdmin(body); };   // not set(): it would redraw at once, with no takeover
  const on = (k) => (shuffling ? (window.Season && window.Season.held()) || shown : seasonal) === k;
  const all = el("div", "swatches"); Object.entries(window.NIGHTDESK_SEASONS).forEach(([k, s]) =>
    all.appendChild(btn(s.label, "tiny" + (on(k) ? " primary" : ""), () => pick(k))));
  row("Show one now", all);
  const packs = el("div", "swatches"); Object.entries(scenes).forEach(([k, s]) =>
    packs.appendChild(btn(s.label, "tiny" + (on(k) ? " primary" : ""), () => pick(k))));
  row("Scenes", packs);
  const pinned = window.NIGHTDESK_SEASONS[seasonal] || scenes[seasonal];
  if (pinned) body.appendChild(el("p", "ftext", pinned.label + " stays until you change it: shuffling is off. Choose Shuffle scenes to rotate again."));
  body.appendChild(el("p", "ftext", "Clearing the whiteboard's Waiting on you is celebrated, more with Lively motion and not at all with Off."));
  body.appendChild(btn("Preview the celebration", "tiny", () => celebrate()));
}
// Models (#187; tiers.py): the tier tables, who uses which tier, and the second reviewer. config.toml gives the
// starting values; what is saved here lies over it and applies at once. The page is the only writer.
function modelsAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "A tier is a model and an effort level. Light, Normal, Hard and Premium mean what each agent's table says; each kind of work uses a tier (Default adds no flag: the agent's own choice), or a model of its own (Model…: for that agent only; the others keep their own). A tier picked when starting a session wins, and a project's card can set its own. Saved here, it applies to sessions started from now on, and moves the chief's and the support desk to it once their turn is over; config.toml gives the starting values."));
  api("/api/models").then((d) => {
    const f = d.in_force; const tiersL = d.tiers;
    if (d.error) body.appendChild(el("div", "cmeta pwarn", d.error));
    (d.problems || []).forEach((p) => body.appendChild(el("div", "cmeta pwarn", "Claude Code would refuse " + p)));
    const row = (t, node, note) => { const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", t)); r.appendChild(node); if (note) r.title = note; body.appendChild(r); return r; };
    const chipsOf = (opts, cur, onpick) => { const box = el("div", "picker");
      opts.forEach(([v, t]) => { const c = el("button", "pchip", t); c.setAttribute("aria-pressed", String(v === cur));
        c.addEventListener("click", () => { box.querySelectorAll(".pchip").forEach((x) => x.setAttribute("aria-pressed", "false")); c.setAttribute("aria-pressed", "true"); onpick(v); });
        box.appendChild(c); }); return box; };
    const st = { provider: f.provider, tables: {}, roles: {}, review2: "", other: !!f.other_than_author };
    const agentsL = [...new Set(Object.keys(f.tables).concat(d.agents || []))];   // each agent with a tier table
    let onProvider = [];      // the pickers that open on New session's agent, redrawn when it changes
    row("New session starts on", chipsOf(agentsL.map((a) => [a, a]), f.provider, (v) => { st.provider = v; relabel(); onProvider.forEach((f) => f()); }));
    body.appendChild(el("div", "label flabel", "What each tier means"));
    Object.entries(f.tables).forEach(([prov, table]) => {
      st.tables[prov] = {};
      tiersL.forEach((t) => {
        const [m0, e0] = (table[t] || "").split(" "); const r = el("div", "picker");
        // dropdowns from the agent's own list (modelField, effortField); the line's own model and effort are always
        // offered, so a Save never drops them
        const a = (d.agent_models || {})[prov];
        const mi = modelField(a, m0 || "", prov), es = effortField(a, m0 || "", e0 || "");
        mi.addEventListener(mi.tagName === "SELECT" ? "change" : "input", () => es.refill(mi.value.trim()));
        r.appendChild(mi); r.appendChild(es);
        // No model: nothing for this line (an effort alone is never saved as a model, and a gap is never saved as "")
        st.tables[prov][t] = () => mi.value.trim() ? [mi.value.trim(), es.value].filter(Boolean).join(" ") : null;
        row(prov + " · " + t[0].toUpperCase() + t.slice(1), r);
      });
    });
    body.appendChild(el("div", "label flabel", "Who uses which tier"));
    // Claude Code's own default model (owner item 725): the model line in its settings.json, written only from here
    const cd = d.claude_default;
    if (cd) { const r = el("div", "picker");
      if (cd.error) r.appendChild(el("span", "cmeta pwarn", cd.error));
      else { const sel = el("select", "finput short"); [...new Set([cd.model || ""].concat(cd.choices || []))].forEach((x) => { const o = el("option", "", x || "(none set: your plan's default)"); o.value = x; sel.appendChild(o); });
        sel.value = cd.model || ""; sel.style.width = "auto"; sel.style.maxWidth = "100%"; r.appendChild(sel);   // the whole id shows
        r.appendChild(btn("Set", "tiny", async () => { if (!sel.value || sel.value === cd.model) return;
          if (!(await confirmBox("Make " + sel.value + " Claude Code's default model? This changes " + cd.path + ", so Claude Code sessions start on it, in Nightdesk and outside it, unless a project's own settings or ANTHROPIC_MODEL name another. The file is backed up first.", "Set it"))) return;
          try { await post("/api/models/claude-default", { model: sel.value }); toast("Claude Code's default is now " + sel.value + ". Running sessions keep theirs until they restart."); modelsAdmin(body); } catch (e) { toast(e.message, true); } }));
        if (cd.can_undo) r.appendChild(btn("Undo", "tiny", async () => { try { const x = await post("/api/models/claude-default", { undo: true }); toast("Undone: " + x.how + "."); modelsAdmin(body); } catch (e) { toast(e.message, true); } })); }
      const cr = row("Claude Code's own default", r, "Default adds no flag, so Claude Code starts on this");
      body.insertBefore(cr, body.querySelector(".wsrow"));
      body.insertBefore(el("div", "cmeta", "Claude Code's own default model, from " + cd.path + ": Default uses it, unless a project's own settings or ANTHROPIC_MODEL name another. Changing it here changes Claude Code's default outside Nightdesk too. Only that line is changed; the file is backed up first, and Undo puts it back while the model is still the one set here. Set and Undo reload this form: save other changes here first."), cr); }
    const dfl = (a) => ((d.defaults || {})[a] || {});   // what Default starts each agent on (tiers.default_shown)
    // Default as each role really runs it (tiers.role_defaults): quick chat and the brief their own model, the desks,
    // night tasks and the first reviewer Claude Code's; sessions and workers the agent New session starts on, and the
    // second reviewer its saved agent. Redrawn when New session's agent changes.
    const dfltOf = (role) => (d.role_defaults || {})[role] || dfl(role === "review2" ? st.review2 : st.provider);
    const defChips = [];
    const relabel = () => defChips.forEach(([role, c]) => { const x = dfltOf(role); c.textContent = "Default" + (x.label ? " · " + x.label : ""); c.title = x.title || ""; });
    const tierOpts = [["default", "Default"]].concat(tiersL.map((t) => [t, t[0].toUpperCase() + t.slice(1)]));
    body.appendChild(el("div", "cmeta", "Default adds no flag, so each agent starts on its own choice: "
      + Object.keys(d.defaults || {}).map((a) => a + " " + (dfl(a).label || "unknown")).join(", ") + ". Hover a Default chip for where it comes from."));
    const am = d.agent_models || {};
    const rv = f.roles.find((r) => r.role === "review2"); st.review2 = (rv && rv.provider) || "grok";
    // the agent a role's picker opens on: Claude Code for the desks, night tasks (the night shift runs Claude Code),
    // quick chat, the brief and the /code-review; New session's agent for sessions and workers (redrawn when it
    // changes, while nothing is typed). review2's offers either agent, opening on its saved one
    const CLAUDE_ROLES = ["chief", "support", "night", "quick", "news", "review1"];
    let redrawReview2 = () => {};
    f.roles.forEach((r) => { st.roles[r.role] = r.tier;
      // or a model of the role's own (tiers.parse_custom): "Model…" opens the picker, and what it holds is saved
      // review2's model applies to Grok's reviews and Claude Code's second review (rule 9): either agent's, from its own
      const pick = () => r.role === "review2" ? { start: st.review2 } : { start: CLAUDE_ROLES.includes(r.role) ? "claude" : st.provider };
      let custom = !!r.custom, mp = modelPick(am, r.custom, (v) => { st.roles[r.role] = v; }, pick()); mp.hidden = !custom;
      const box = chipsOf(tierOpts.concat([["custom", "Model…"]]), r.custom ? "custom" : r.tier, (v) => {
        custom = v === "custom"; mp.hidden = !custom; st.roles[r.role] = custom ? mp.choice() : v; });
      defChips.push([r.role, box.firstChild]); box.appendChild(mp);
      const redraw = () => {                               // a picker for the agent it now opens on
        const next = modelPick(am, null, (v) => { st.roles[r.role] = v; }, pick()); next.hidden = !custom;
        mp.replaceWith(next); mp = next; if (custom) st.roles[r.role] = mp.choice(); };
      if (r.role === "review2") redrawReview2 = redraw;  // a new reviewer agent: a picker of its models only
      else if (!CLAUDE_ROLES.includes(r.role)) onProvider.push(() => { if (!mp.choice()) redraw(); });
      const rw = row(r.words, box);
      if (r.role === "news" && d.news_picked) rw.appendChild(el("span", "cmeta pwarn", "The brief uses " + d.news_picked + ", picked under Morning brief: choose Its tier there for this to apply.")); });
    relabel();
    // who reviews is rule 9's (owner item 765), set per project on its card: the old second-reviewer settings are
    // left as saved, unshown and unused
    body.appendChild(el("div", "cmeta", "Who reviews a pull request is set on each project's card: by default an agent other than the one that wrote it (rule 9). A second review is only for changes to sign-in, security, permissions or data migrations. The two review rows above set the model those reviews run on."));
    // only what differs from config.toml is saved, so a later config.toml edit still shows through the rest
    const b = d.base; const baseRole = Object.fromEntries(b.roles.map((r) => [r.role, r.role === "review2" && !r.custom ? (r.provider || "grok") + " " + r.tier : r.tier]));
    // the second reviewer's own model names its agent itself: the provider chips apply to a tier only
    const r2 = () => (st.roles.review2 || "").includes(":") ? st.roles.review2 : st.review2 + " " + st.roles.review2;
    const settings = () => { const tiersO = {}, roles = {}, out = {};
      if (st.provider !== b.provider) tiersO.provider = st.provider;
      Object.entries(st.tables).forEach(([p, t]) => Object.entries(t).forEach(([k, fn]) => { const v = fn();
        if (v !== null && v !== ((b.tables[p] || {})[k] || "")) (tiersO[p] = tiersO[p] || {})[k] = v; }));
      Object.entries(Object.assign({}, st.roles, { review2: r2() })).forEach(([r, v]) => { if (v !== baseRole[r]) roles[r] = v; });
      if (Object.keys(tiersO).length) out.tiers = tiersO;
      if (Object.keys(roles).length) out.roles = roles;
      if (st.other !== !!b.other_than_author) out.reviews = { other_than_author: st.other };
      return out; };
    // a saved setting that cannot be used now: shown with why, and kept by a Save until the owner drops it (a Save
    // never loses it unseen); a value picked in the form for the same place replaces it
    const keep = new Map();
    (d.unused || []).forEach((u) => { keep.set(u.path, u.value);
      const r = el("div", "picker"); r.appendChild(el("span", "cmeta pwarn", "Saved " + JSON.stringify(u.value) + ", not used: " + u.error));
      const drop = el("input"); drop.type = "checkbox"; drop.title = "Drop it on the next Save";
      drop.addEventListener("change", () => { if (drop.checked) keep.delete(u.path); else keep.set(u.path, u.value); });
      const lab = el("label", "cmeta"); lab.appendChild(drop); lab.appendChild(document.createTextNode(" drop it")); r.appendChild(lab);
      row(u.path, r); });
    const withKept = (out) => { keep.forEach((v, path) => { const ks = path.split("."); let node = out;
      ks.slice(0, -1).forEach((k) => { node = node[k] = node[k] || {}; }); if (!(ks[ks.length - 1] in node)) node[ks[ks.length - 1]] = v; });
      return out; };
    const acts = el("div", "picker");
    if (d.save_refused) body.appendChild(el("div", "cmeta pwarn", d.save_refused));   // config.toml first: a Save could drop a saved value
    if (!d.save_refused) acts.appendChild(btn("Save", "tiny primary", async () => {
      const blank = f.roles.find((r) => st.roles[r.role] === "");
      if (blank) return toast("Type or pick a model for " + blank.words + ", or pick a tier.", true);
      try { const x = await post("/api/models", { settings: withKept(settings()) });
        toast(["Saved. Sessions started from now on use it."].concat(x.desks || []).join(" ")); modelsAdmin(body); } catch (e) { toast(e.message, true); } }));
    if (!d.save_refused && Object.keys(d.saved || {}).length) acts.appendChild(btn("Use config.toml's", "tiny", async () => { try { await post("/api/models", { reset: true }); toast("Back to config.toml's settings."); modelsAdmin(body); } catch (e) { toast(e.message, true); } }));
    body.appendChild(acts);
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}
function newsAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "A short TL;DR of the news on your topics, posted on the whiteboard as a sticky note (which also sends a notification). It is one run of Claude that may only search and read the web: no commands, no files, nothing saved. Yesterday's brief is taken down when today's arrives."));
  api("/api/news").then((n) => {
    const save = async (b) => { try { await post("/api/news", b); toast("Saved."); } catch (e) { toast(e.message, true); } newsAdmin(body); };
    const row = (t, node) => { const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", t)); r.appendChild(node); body.appendChild(r); };
    const topics = el("textarea", "msg"); topics.value = n.topics.join("\n"); topics.rows = Math.max(3, n.topics.length + 1); topics.placeholder = "one topic per line";
    const tbox = el("div", "col"); tbox.style.flex = "1"; tbox.appendChild(topics); tbox.appendChild(btn("Save topics", "tiny primary", () => save({ topics: topics.value }))); row("Topics, one per line", tbox);
    const at = el("input", "finput short"); at.type = "time"; at.value = n.at_time || "07:30"; at.addEventListener("change", () => save({ at_time: at.value })); row("Time", at);
    const days = new Set((n.days || "").split(",").filter(Boolean)); const dbox = el("div", "swatches");
    ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].forEach((d) => dbox.appendChild(btn(d, "tiny" + (days.has(d) ? " primary" : ""), () => {
      if (days.has(d)) days.delete(d); else days.add(d); save({ days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].filter((x) => days.has(x)).join(",") }); })));
    row("Days", dbox);
    const mbox = el("div", "swatches");   // "Its tier": Admin, Models decides (the pick here, when made, wins over it)
    mbox.appendChild(btn("Its tier", "tiny" + (n.picked ? "" : " primary"), () => save({ model: "tier" })));
    n.models.forEach((m) => mbox.appendChild(btn(m, "tiny" + (n.picked && n.model === m ? " primary" : ""), () => save({ model: m })))); row("Model", mbox);
    const last = n.last ? n.last.status + " · " + new Date(n.last.at * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }) + (n.last.result ? " · " + n.last.result : "") : "has not run yet";
    row("Last brief", el("span", "cmeta", last + (n.enabled ? "" : " · paused (Routines)")));
    body.appendChild(btn("Write one now", "tiny", async () => { try { await post("/api/jobs/" + n.job_id, { action: "run" }); toast("Writing the brief. It appears on the whiteboard in a minute or two."); } catch (e) { toast(e.message, true); } }));
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}
// Quick chat: the small model with no tools. The conversation lives in this page only.
const quickState = { msgs: [] };
function quickChat(chief) {
  const m = modal("Quick chat", "narrow quick");
  m.body.appendChild(el("div", "qnote", "Small model, no tools: it cannot see your sessions or files, and nothing is saved. For anything about your work, send it to the chief instead."));
  const log = el("div", "qlog"); m.body.appendChild(log);
  const draw = () => { log.textContent = ""; quickState.msgs.forEach((q) => log.appendChild(q.role === "user" ? el("div", "qmsg user", q.text)
    : (() => { const d = el("div", "qmsg assistant"); d.appendChild(md(q.text)); return d; })()));
    if (!quickState.msgs.length) log.appendChild(el("div", "cempty", "Ask anything quick: a word, a command, a fact.")); log.scrollTop = log.scrollHeight; };
  const inp = el("div", "qin"); const t = el("textarea", "msg"); t.placeholder = "a quick question"; t.maxLength = 8000; inp.appendChild(t); m.body.appendChild(inp);
  let busy = false;
  const ask = async () => { const text = t.value.trim(); if (!text || busy) return; busy = true; quickState.msgs.push({ role: "user", text }); t.value = ""; draw();
    const wait = el("div", "qmsg pending", "thinking"); log.appendChild(wait); log.scrollTop = log.scrollHeight;
    try { const r = await post("/api/quick", { messages: quickState.msgs }); quickState.msgs.push({ role: "assistant", text: r.text }); }
    catch (e) { quickState.msgs.pop(); t.value = text; if (e.message !== "signed out") toast(e.message, true); }
    busy = false; draw(); t.focus(); };
  t.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(); } });
  m.foot.appendChild(btn("New chat", "", () => { quickState.msgs = []; draw(); t.focus(); }));
  const toChief = btn("Send to the chief", "", async () => {
    const text = t.value.trim(); if (!text) return toast("Write the message first.", true);
    if (!chief || !chief.session_id) return toast("The chief is not at its desk. Call it in from the office first.", true);
    try { const r = await post("/api/sessions/" + chief.session_id + "/reply", { text }); t.value = ""; toast(r.state === "delivered" ? "Sent to the chief." : "Queued for the chief: " + (r.note || "it is busy") + "."); }
    catch (e) { if (e.message !== "signed out") toast(e.message, true); } });
  toChief.title = "Types this into the chief's session instead (uses the chief's context)."; if (chief !== undefined) m.foot.appendChild(toChief);
  m.foot.appendChild(btn("Ask", "primary", ask)); draw(); t.focus();
}
// Notifications. Web push needs a service worker; on an iPhone it also needs the page added to the Home Screen.
const b64ToBytes = (s) => { const b = atob((s + "===".slice((s.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/")); return Uint8Array.from(b, (c) => c.charCodeAt(0)); };
function deviceName() {
  const u = navigator.userAgent; const os = /iPhone/.test(u) ? "iPhone" : /iPad/.test(u) ? "iPad" : /Android/.test(u) ? "Android" : /Mac OS X/.test(u) ? "Mac" : /Windows/.test(u) ? "Windows" : /Linux/.test(u) ? "Linux" : "a device";
  const br = /Edg\//.test(u) ? "Edge" : /Firefox\//.test(u) ? "Firefox" : /Chrome\//.test(u) ? "Chrome" : /Safari\//.test(u) ? "Safari" : "browser";
  return os + (matchMedia("(display-mode: standalone)").matches || navigator.standalone ? " (Home Screen app)" : " · " + br);
}
async function pushStatus(server) {
  const ios = /iPhone|iPad/.test(navigator.userAgent), standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window))
    return { can: false, why: ios && !standalone ? "On an iPhone, open this page in Safari, tap Share, then Add to Home Screen. Open Nightdesk from the Home Screen and come back here." : "This browser cannot receive push notifications." };
  if (!isSecureContext) return { can: false, why: "Push needs the https address (the tailnet one), not plain http." };
  if (Notification.permission === "denied") return { can: false, why: "Notifications are blocked for this site in the browser's settings. Allow them there, then reload." };
  const reg = await navigator.serviceWorker.ready; const sub = await reg.pushManager.getSubscription();
  const known = sub && server.devices.some((d) => d.service === new URL(sub.endpoint).hostname);
  return { can: true, reg, sub: known ? sub : null };
}
function updatesAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "With this on, Nightdesk runs one Claude Code update a night instead of every session trying at once (which is what shows \"Auto-update failed\"). A running session keeps the version it started with, so afterwards, within three hours of the update time, each session that is behind is moved: ended and resumed, its whole conversation kept, as after a reboot. Only when it is safe: idle 10 minutes or more, no question on screen, no background command, no mail waiting. Nothing moves when nothing is newer. A moved session's next reply reads its whole conversation again (no warm cache), and any mode you switched by hand (shift+tab) returns to your default."));
  api("/api/updates").then((u) => {
    const set = async (k, v) => { try { await post("/api/clock", { [k]: v }); toast("Saved."); } catch (e) { toast(e.message, true); } updatesAdmin(body); };
    const r1 = el("div", "wsrow"); r1.appendChild(el("span", "ftitle cl", "Nightdesk keeps Claude Code up to date"));
    r1.appendChild(btn(u.enabled ? "on" : "off", "tiny" + (u.enabled ? " primary" : ""), () => set("updates", u.enabled ? "0" : "1"))); body.appendChild(r1);
    const r2 = el("div", "wsrow"); r2.appendChild(el("span", "ftitle cl", "Update at")); const i = el("input", "finput short"); i.type = "time"; i.value = u.at;
    i.addEventListener("change", () => set("updates_at", i.value)); r2.appendChild(i); body.appendChild(r2);
    body.appendChild(el("div", "cmeta", "Installed: " + (u.installed || "unknown") + (u.last ? " · last run " + ago(new Date(u.last.started_at * 1000).toISOString()) + ": " + (u.last.result || u.last.status) : " · not run yet")));
    if (u.enabled) body.appendChild(btn("Update now", "tiny", async () => { try { await post("/api/updates", { action: "run" }); toast("Updating. The result shows here in a minute."); } catch (e) { toast(e.message, true); } }));
    body.appendChild(el("div", "label", "Sessions on an older version"));
    if (!u.behind.length) body.appendChild(el("div", "cempty", "None. Every running session is on " + (u.installed || "the installed version") + "."));
    u.behind.forEach((s) => { const r = el("div", "devrow"); r.appendChild(el("span", "", s.name)); r.appendChild(el("span", "cmeta", s.running));
      r.appendChild(el("span", s.why ? "cmeta" : "ok", s.why ? "waits: " + s.why : "ready to move")); body.appendChild(r); });
    if (u.behind.some((s) => !s.why)) body.appendChild(btn("Move the ready ones now", "tiny primary", async () => {
      try { const r = await post("/api/updates", { action: "move" }); toast(r.moved.length ? "Moved: " + r.moved.join(", ") + ". Their conversations are kept." : "None could be moved just now."); } catch (e) { toast(e.message, true); } updatesAdmin(body); }));
  }).catch((e) => body.appendChild(el("div", "err", e.message)));
}
function screenAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "Some things only you can do happen in the browser the agents drive on this machine: signing in to a store, a two-factor code. The host screen shows that desktop here so you can do them from anywhere. It starts only when you open it, listens on no network port, shares no clipboard, and stops when you close it. Splashtop, RDP and the VM console keep working beside it. Anyone signed in to Nightdesk can use it, as they can the terminal."));
  api("/api/screen").then((s) => {
    const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", "Host screen"));
    r.appendChild(btn(s.enabled ? "on" : "off", "tiny" + (s.enabled ? " primary" : ""), async () => {
      try { await post("/api/clock", { host_screen: s.enabled ? "0" : "1" }); await poll(); toast(s.enabled ? "Host screen off." : "Host screen on."); } catch (e) { toast(e.message, true); } screenAdmin(body); }));
    if (s.enabled) r.appendChild(btn("Open", "tiny", () => hostScreen()));
    body.appendChild(r);
    body.appendChild(el("div", "cmeta", !s.installed ? "x11vnc is not installed (sudo apt install x11vnc)." :
      !s.display ? "No desktop display found: nothing of yours is running on a screen." :
      "Display " + s.display + " (found from " + s.via + ")" + (s.open ? " · open now" : "") + "."));
  }).catch((e) => body.appendChild(el("div", "err", e.message)));
}
function notifyAdmin(body) {
  body.textContent = "";
  body.appendChild(el("p", "ftext", "Nightdesk sends a notification when a line is added to Waiting on you, or a sticky note appears. It carries a one-line summary and a link to the board, never a session's content. A private workspace (set in Workspaces) shows only its name. Quiet hours hold every channel; what arrived meanwhile comes as one notification when they end."));
  Promise.all([api("/api/notify"), api("/api/clock")]).then(async ([n, c]) => {
    const here = el("div", "wsrow"); here.appendChild(el("span", "ftitle cl", "This device")); body.appendChild(here);
    let st; try { st = await pushStatus(n); } catch (e) { st = { can: false, why: e.message }; }
    if (!st.can) here.appendChild(el("span", "cmeta", st.why));
    else if (st.sub) { here.appendChild(el("span", "pill live", "on"));
      here.appendChild(btn("Turn off here", "tiny", async () => { try { await post("/api/notify/unsubscribe", { endpoint: st.sub.endpoint }); await st.sub.unsubscribe(); toast("Off for this device."); } catch (e) { toast(e.message, true); } notifyAdmin(body); })); }
    else here.appendChild(btn("Turn on for this device", "primary", async () => {
      try { if (await Notification.requestPermission() !== "granted") throw new Error("Notifications were not allowed.");
        const sub = await st.reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(n.public_key) });
        await post("/api/notify/subscribe", { subscription: sub.toJSON(), device: deviceName() }); toast("On for this device. Send a test to check.");
      } catch (e) { if (e.message !== "signed out") toast(e.message, true); } notifyAdmin(body); }));
    body.appendChild(el("div", "label", "Devices"));
    if (!n.devices.length) body.appendChild(el("div", "cempty", "No device has turned notifications on yet."));
    n.devices.forEach((d) => { const r = el("div", "devrow"); r.appendChild(el("span", "", d.device)); r.appendChild(el("span", "cmeta", d.service));
      r.appendChild(el("span", "cmeta", d.last_ok ? "last delivered " + ago(new Date(d.last_ok * 1000).toISOString()) : "nothing delivered yet"));
      if (d.last_error) r.appendChild(el("span", "err", d.last_error));
      r.appendChild(btn("Remove", "tiny", async () => { try { await post("/api/notify/unsubscribe", { id: d.id }); } catch (e) { toast(e.message, true); } notifyAdmin(body); })); body.appendChild(r); });
    const setting = async (k, v) => { try { await post("/api/clock", { [k]: v }); toast("Saved."); } catch (e) { toast(e.message, true); } notifyAdmin(body); };
    const sw = (k, on, offText, onText) => { const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", onText)); r.appendChild(btn(c.settings[k] === "1" ? "on" : "off", "tiny" + (c.settings[k] === "1" ? " primary" : ""), () => setting(k, c.settings[k] === "1" ? "0" : "1"))); body.appendChild(r); };
    sw("notify", true, "", "Notify about new waiting lines"); sw("quiet", true, "", "Quiet hours" + (n.quiet_now ? " (quiet now)" : ""));
    [["quiet_start", "Quiet from"], ["quiet_end", "Quiet until"]].forEach(([k, t]) => { const r = el("div", "wsrow"); r.appendChild(el("span", "ftitle cl", t));
      const i = el("input", "finput short"); i.type = "time"; i.value = c.settings[k]; i.addEventListener("change", () => setting(k, i.value)); r.appendChild(i); body.appendChild(r); });
    const nr = el("div", "wsrow"); nr.appendChild(el("span", "ftitle cl", "ntfy topic (optional)")); const ni = el("input", "finput"); ni.placeholder = "https://ntfy.sh/a-long-random-name"; ni.value = n.ntfy_url;
    ni.addEventListener("change", async () => { try { await post("/api/notify/ntfy", { url: ni.value }); toast(ni.value ? "ntfy set." : "ntfy off."); } catch (e) { toast(e.message, true); ni.value = n.ntfy_url; } }); nr.appendChild(ni); body.appendChild(nr);
    body.appendChild(el("p", "ftext", "ntfy is a second channel for any phone with the ntfy app. Anyone who knows the topic name can read it on the public server, so use a long random name, or your own ntfy server."));
    body.appendChild(btn("Send a test", "tiny", async () => { try { const r = await post("/api/notify/test"); toast(r.sent ? "Sent to " + r.sent + "." : "Nothing was delivered: " + r.channels.map((x) => x.channel + " " + (x.detail || "")).join("; "), !r.sent); } catch (e) { toast(e.message, true); } notifyAdmin(body); }));
    if (n.recent.length) { body.appendChild(el("div", "label", "Recent"));
      n.recent.forEach((x) => { const r = el("div", "devrow"); r.appendChild(el("span", "cmeta", new Date(x.at * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" })));
        r.appendChild(el("span", "", x.title)); r.appendChild(el("span", "cmeta", x.detail || "")); body.appendChild(r); }); }
  }).catch((e) => body.appendChild(el("div", "empty", e.message)));
}

// ---- sign in -------------------------------------------------------------
function showLogin(msg) { $("app").hidden = true; $("login").hidden = false; $("login-err").textContent = msg || ""; $("pass").focus(); }
async function showApp() { $("login").hidden = true; $("app").hidden = false; syncLook(); drawFrame(); await poll(); await load(); }   // poll first: views need the workspaces and switches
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
  if (state.tab === "sprint" || state.tab === "projects") filterCards(); else if (state.tab === "admin") filterAdmin(); else load(); }, 220); });
$("deep").addEventListener("click", () => { state.deep = !state.deep; load(); });
hoverCard($("usage"), usageText);

drawBrand(); drawSeason();
// Pull down to reload. Only in the installed app, which has no browser reload button: a full reload, so a
// new deploy's page code arrives too (the Refresh button only fetches data again). It never starts inside a
// dialog or a panel scrolled down, and never throws away something being typed.
const PULL_FULL = 80;
function pullToReload(force) {
  const standalone = (window.matchMedia && matchMedia("(display-mode: standalone)").matches) || navigator.standalone === true;
  if (!(standalone || force) || document.querySelector(".ptr")) return;
  const ind = el("div", "ptr"); ind.appendChild(icon("refresh")); document.body.appendChild(ind);
  let y0 = null, pull = 0;
  const scrolledInside = (n) => { for (; n && n !== document.body; n = n.parentElement) if (n.scrollTop > 0) return true; return false; };
  const reset = () => { y0 = null; pull = 0; ind.classList.remove("on", "ready"); ind.style.setProperty("--pull", "0px"); };
  document.addEventListener("touchstart", (e) => {
    y0 = e.touches.length === 1 && window.scrollY <= 0 && !modalOpen() && !scrolledInside(e.target) ? e.touches[0].clientY : null; pull = 0; }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    if (window.scrollY > 0 || e.touches.length !== 1) { reset(); return; }
    pull = Math.max(0, e.touches[0].clientY - y0);
    ind.style.setProperty("--pull", Math.min(pull, PULL_FULL * 1.5) * .7 + "px"); ind.style.setProperty("--turn", Math.min(pull / PULL_FULL, 1.5) * 270 + "deg");
    ind.classList.toggle("on", pull > 10); ind.classList.toggle("ready", pull >= PULL_FULL); }, { passive: true });
  document.addEventListener("touchend", () => {
    if (y0 === null) return;
    const go = pull >= PULL_FULL; reset();
    if (!go) return;
    if ([...document.querySelectorAll("textarea")].some((t) => t.value.trim())) { toast("Not reloaded: finish or clear what you are typing first.", true); return; }
    ind.classList.add("on", "busy"); ind.style.setProperty("--pull", PULL_FULL * .7 + "px"); location.reload(); }, { passive: true });
  document.addEventListener("touchcancel", reset, { passive: true });
}
pullToReload();

(async function start() {
  const fromHash = location.hash.slice(1); if (TABS.some((t) => t.id === fromHash)) { state.tab = fromHash; state.firstLook = false; }
  const askSid = /^q=([0-9a-f-]{36})$/.exec(fromHash);   // a notification about a question opens that session
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
    navigator.serviceWorker.addEventListener("message", (e) => { const h = e.data && e.data.nightdesk === "open" && (e.data.hash || "").slice(1);
      const q = h && /^q=([0-9a-f-]{36})$/.exec(h);
      if (q) interact(q[1]); else if (h && TABS.some((t) => t.id === h)) goTab(h); });
  }
  try {
    const s = await api("/api/state");
    if (!s.configured) return showLogin("No passphrase is set yet. Run `nd passwd` on the host, then reload.");
    if (s.authed) { await showApp(); if (askSid) { history.replaceState(null, "", "#sprint"); interact(askSid[1]); } } else showLogin();
  } catch (e) { showLogin(e.message); }
  setInterval(poll, 5000);
})();
