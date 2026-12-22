// The Night Office: every running session is a lit window in a building across the top of
// every tab. Working windows glow and flicker at the session's own heartbeat (how recently it
// wrote to its transcript) with what it is doing underneath; a window waiting on you pulses
// amber with a "?"; an idle one is dark, with a dot until you have read its reply. A new session
// switches its light on (from the + button); an ended one goes dark. Workers sit on the floor
// above. The browser tab's title and icon carry the count, so another tab shows it too.
"use strict";
(function () {
  const T = { wins: new Map(), first: true, order: "", sheets: {}, icon: "", baseIcon: null };
  const LOOKS = () => window.NIGHTDESK_LOOKS || {};
  // Each look's frames, drawn once, then shown as a stepping sprite sheet.
  function paint(el, id, scale) {
    const L = LOOKS()[id] || LOOKS().typist; if (!L || !window.Pixel) return;
    const sh = T.sheets[id] || (T.sheets[id] = window.Pixel.sheet(L.frames));
    const W = sh.w * scale, H = sh.h * scale;
    el.style.cssText = "width:" + W + "px;height:" + H + "px;background-image:url(" + sh.url + ");background-size:" + (W * sh.n) + "px " + H
      + "px;--sw:" + (W * sh.n) + "px;--n:" + sh.n + ";--ft:" + ((L.t || 0.25) * sh.n).toFixed(2) + "s";
  }
  // The pencil: pick this project's animation from all of them, each shown running.
  function picker(s) {
    if (typeof modal !== "function") return;
    const m = modal("Animation for " + (s.name || s.project || "this project"), "wide");
    m.body.appendChild(mk("p", "ftext", "Every session in " + (s.project || "this project") + " shows it while it works. New projects get one at random."));
    const grid = mk("div", "lookgrid"); m.body.appendChild(grid);
    const pickIt = async (id) => {
      try { await post("/api/looks", { key: s.look_key, look: id }); m.close(); toast((LOOKS()[id] || {}).label + " it is."); await poll(); }
      catch (e) { toast(e.message, true); } };
    Object.entries(LOOKS()).forEach(([id, L]) => {
      const t = mk("button", "looktile" + (id === s.look ? " current" : "")); t.type = "button"; t.title = L.label;
      const pane = mk("span", "pane"); const sp = mk("i", "sil"); paint(sp, id, 3); pane.appendChild(sp); t.appendChild(pane);
      t.appendChild(mk("span", "nm", L.label)); t.addEventListener("click", () => pickIt(id)); grid.appendChild(t); });
    m.foot.appendChild(btn("Surprise me", "", () => { const ids = Object.keys(LOOKS()).filter((x) => x !== s.look); pickIt(ids[Math.floor(Math.random() * ids.length)]); }));
    m.foot.appendChild(btn("Close", "", () => m.close()));
  }
  const $ = (id) => document.getElementById(id);
  const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const seenKey = (sid) => "nightdesk.seen." + sid;

  function beat(b) { return b == null ? "4s" : b < 4 ? ".6s" : b < 15 ? "1.3s" : b < 60 ? "2.6s" : "5s"; }
  function since(iso) {
    if (!iso) return ""; const s = (Date.now() - Date.parse(iso)) / 1000;
    return s < 90 ? "just now" : s < 3600 ? Math.round(s / 60) + "m" : s < 86400 ? Math.round(s / 3600) + "h" : Math.round(s / 86400) + "d";
  }
  // A question on screen (a dialog, or auto mode's block on an idle session) is waiting on you.
  function kind(s) { return s.prompt ? "waiting" : s.status === "starting" ? "starting" : s.activity === "waiting" ? "waiting" : s.activity === "working" ? "working" : "idle"; }
  function unread(s) { return kind(s) === "idle" && s.activity_at && (localStorage.getItem(seenKey(s.session_id)) || "") < s.activity_at; }
  function caption(s) {
    const k = kind(s);
    if (k === "starting") return "switching on…";
    if (k === "waiting") return s.prompt && (s.prompt.kind === "blocked" || s.prompt.kind === "review") ? "blocked: needs you" : "needs you";
    if (k === "working") return s.doing || (s.beat != null && s.beat > 120 ? "quiet " + since(new Date(Date.now() - s.beat * 1000).toISOString()) : "working");
    const t = since(s.activity_at);
    return (unread(s) ? "new reply" : "idle") + (t ? " · " + t : "");
  }

  function make(s) {
    const w = mk("div", "win"); w.dataset.sid = s.session_id;
    const open = mk("button", "winopen"); open.type = "button";
    const pane = mk("span", "pane"); pane.appendChild(mk("i", "sil")); pane.appendChild(mk("b", "q", "?")); pane.appendChild(mk("i", "dot"));
    open.appendChild(pane); open.appendChild(mk("span", "nm")); open.appendChild(mk("span", "now")); w.appendChild(open);
    const edit = mk("button", "winedit", "✎"); edit.type = "button"; edit.title = "Change this project's animation"; edit.setAttribute("aria-label", edit.title);
    edit.addEventListener("click", (e) => { e.stopPropagation(); picker(w._s || s); }); w.appendChild(edit);
    open.addEventListener("click", () => {
      localStorage.setItem(seenKey(s.session_id), w.dataset.at || new Date().toISOString()); w.classList.remove("unread");
      if (typeof interact === "function") interact(s.session_id);
    });
    return w;
  }
  function update(w, s) {
    w._s = s;
    const k = kind(s), cls = "win " + k + (unread(s) ? " unread" : "") + (w.classList.contains("on") ? " on" : "");
    if (w.className !== cls) w.className = cls;
    w.style.setProperty("--beat", beat(s.beat));
    w.dataset.at = s.activity_at || "";
    const look = s.look || "typist";
    if (w.dataset.look !== look) { w.dataset.look = look; paint(w.querySelector(".sil"), look, 3); }
    const name = s.name || s.project || s.session_id.slice(0, 8), cap = caption(s);
    const nm = w.querySelector(".nm"), now = w.querySelector(".now");
    if (nm.textContent !== name) nm.textContent = name;
    if (now.textContent !== cap) now.textContent = cap;
    w.firstChild.title = name + " · " + cap + (s.project && s.project !== name ? " · " + s.project : "") + ". Click to open.";
  }
  function arrive(w) {
    w.classList.add("on"); setTimeout(() => w.classList.remove("on"), 1500);
    if (document.documentElement.dataset.motion === "off") return;
    const from = document.querySelector('[data-round="plus"]'); if (!from || !w.animate) return;
    const a = from.getBoundingClientRect(), b = w.getBoundingClientRect();
    const spark = mk("i", "flylight"); spark.style.left = (a.left + a.width / 2) + "px"; spark.style.top = (a.top + a.height / 2) + "px";
    document.body.appendChild(spark);
    spark.animate([{ transform: "translate(-50%,-50%) scale(1)", opacity: 1 },
      { transform: "translate(calc(-50% + " + (b.left + b.width / 2 - a.left - a.width / 2) + "px), calc(-50% + " + (b.top + 18 - a.top - a.height / 2) + "px)) scale(.6)", opacity: .9 }],
    { duration: 700, easing: "cubic-bezier(.3,.7,.3,1)" }).onfinish = () => spark.remove();
  }
  function tab(work, wait) {
    const t = wait ? "(" + wait + ") needs you · Nightdesk" : work ? "● " + work + " working · Nightdesk" : "Nightdesk";
    if (document.title !== t) document.title = t;
    const key = work + "/" + wait; if (T.icon === key) return; T.icon = key;
    const link = document.querySelector('link[rel="icon"]'); if (!link) return;
    if (T.baseIcon === null) T.baseIcon = link.href;
    if (!work && !wait) { link.href = T.baseIcon; return; }
    const css = getComputedStyle(document.documentElement), acc = css.getPropertyValue("--accent").trim() || "#f60", amb = css.getPropertyValue("--wait").trim() || "#fb0";
    const c = document.createElement("canvas"); c.width = c.height = 32; const x = c.getContext("2d");
    x.fillStyle = "#0c0c0e"; x.fillRect(2, 0, 28, 32);
    for (let i = 0; i < 9; i++) { const col = i < wait ? amb : i < wait + work ? acc : "#26262b"; x.fillStyle = col; x.fillRect(6 + (i % 3) * 8, 5 + Math.floor(i / 3) * 9, 5, 6); }
    link.href = c.toDataURL();
  }

  window.drawTower = function (live) {
    const tower = $("tower"), floors = $("floors"); if (!tower || !floors) return;
    let up = floors.querySelector(".floor.up"), main = floors.querySelector(".floor.main");
    if (!main) { up = mk("div", "floor up"); main = mk("div", "floor main"); floors.appendChild(up); floors.appendChild(main); }
    const ids = new Set(live.map((s) => s.session_id));
    T.wins.forEach((w, sid) => { if (!ids.has(sid)) { T.wins.delete(sid); w.classList.add("leave"); setTimeout(() => w.remove(), 1600); } });
    const fresh = [];
    live.forEach((s) => { let w = T.wins.get(s.session_id); if (!w) { w = make(s); T.wins.set(s.session_id, w); fresh.push(w); } update(w, s); });
    // Stable places: by name, workers on the floor above. Moved only when the set changes.
    const byName = [...live].sort((a, b) => (a.name || "").localeCompare(b.name || ""));
    const order = byName.map((s) => s.session_id + (s.parent && ids.has(s.parent) ? "^" : "")).join(",");
    if (order !== T.order) { T.order = order;
      byName.forEach((s) => (s.parent && ids.has(s.parent) ? up : main).appendChild(T.wins.get(s.session_id))); }
    up.hidden = !up.children.length;
    if (!T.first) fresh.forEach(arrive);
    T.first = false;
    const n = { working: 0, waiting: 0, idle: 0, starting: 0 }; live.forEach((s) => { n[kind(s)] += 1; });
    tower.classList.toggle("dark", !live.length); tower.classList.toggle("busy", n.working + n.starting > 0); tower.classList.toggle("asking", n.waiting > 0);
    const parts = []; if (n.working + n.starting) parts.push((n.working + n.starting) + " working"); if (n.waiting) parts.push(n.waiting + " waiting on you");
    if (n.idle) parts.push(n.idle + " idle");
    const st = $("streettext"), text = live.length ? parts.join(" · ") : "Lights off. Nobody is working.";
    if (st.textContent !== text) st.textContent = text;
    tab(n.working + n.starting, n.waiting);
  };

  // The building or its name plates (one line per session); kept per browser. The street's summary is the fold
  // control, like a board panel's title: ▾ open, ▸ folded (owner: the old strip of bare lights was unreadable).
  const size = () => localStorage.getItem("nightdesk.tower") || "full";
  function applySize() { const t = $("tower"), b = $("towersize"); if (!t || !b) return; const full = size() === "full"; t.dataset.size = size();
    b.firstChild.textContent = full ? "\u25BE" : "\u25B8"; b.setAttribute("aria-expanded", String(full));
    b.title = full ? "Fold the building to name plates, one line per session" : "Open the building"; }
  const b = $("towersize"); if (b) b.addEventListener("click", () => { localStorage.setItem("nightdesk.tower", size() === "full" ? "compact" : "full"); applySize(); });
  applySize();
})();
