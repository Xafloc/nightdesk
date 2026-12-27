// The host screen: a small RFB (VNC) client for the desktop the agents' browser runs on.
// Nightdesk relays the bytes; x11vnc runs only while this window is open. Encodings: Raw and
// CopyRect (the WebSocket is compressed), 32-bit colour. No clipboard, no file transfer.
"use strict";

const KEYSYMS = {
  Backspace: 0xff08, Tab: 0xff09, Enter: 0xff0d, Escape: 0xff1b, Delete: 0xffff, Home: 0xff50, End: 0xff57,
  PageUp: 0xff55, PageDown: 0xff56, ArrowLeft: 0xff51, ArrowUp: 0xff52, ArrowRight: 0xff53, ArrowDown: 0xff54,
  Insert: 0xff63, Shift: 0xffe1, Control: 0xffe3, Alt: 0xffe9, Meta: 0xffe7, CapsLock: 0xffe5,
  F1: 0xffbe, F2: 0xffbf, F3: 0xffc0, F4: 0xffc1, F5: 0xffc2, F6: 0xffc3, F7: 0xffc4, F8: 0xffc5,
  F9: 0xffc6, F10: 0xffc7, F11: 0xffc8, F12: 0xffc9,
};
function keysymOf(key) {
  if (KEYSYMS[key] !== undefined) return KEYSYMS[key];
  if ([...key].length !== 1) return null;
  const cp = key.codePointAt(0);
  return cp < 0x100 ? cp : 0x01000000 + cp;
}

// Bytes arrive in pieces; the parser takes what it needs or waits for more.
class ByteQueue {
  constructor() { this.chunks = []; this.len = 0; }
  push(buf) { const u = new Uint8Array(buf); if (u.length) { this.chunks.push(u); this.len += u.length; } }
  peek(n) { if (this.len < n) return null; const out = new Uint8Array(n); let o = 0;
    for (const c of this.chunks) { const k = Math.min(c.length, n - o); out.set(c.subarray(0, k), o); o += k; if (o === n) break; } return out; }
  take(n) { const out = this.peek(n); if (!out) return null; let left = n;
    while (left > 0) { const c = this.chunks[0]; if (c.length <= left) { left -= c.length; this.chunks.shift(); } else { this.chunks[0] = c.subarray(left); left = 0; } }
    this.len -= n; return out; }
}
const u16 = (b, o) => (b[o] << 8) | b[o + 1];
const u32 = (b, o) => ((b[o] << 24) >>> 0) + (b[o + 1] << 16) + (b[o + 2] << 8) + b[o + 3];
const s32 = (b, o) => u32(b, o) | 0;

const ZOOM_MAX = 4, ZOOM_STEP = 1.25, TAP_SLOP = 8, HOLD_MS = 500;

function hostScreen() {
  const m = modal("Host screen", "wide term screenwin");
  const bar = el("div", "scrbar"); const stat = el("span", "cmeta", "Connecting…"); bar.appendChild(stat);
  const keys = el("span", "cbtns");
  const box = el("div", "scrbox"); const cv = el("canvas", "scrcanvas"); cv.tabIndex = 0; box.appendChild(cv);
  m.body.appendChild(bar); m.body.appendChild(box);
  const typing = el("div", "scrtype"); const ti = el("input", "finput"); ti.placeholder = "Type here to send text to the focused field";
  ti.autocomplete = "off"; ti.autocapitalize = "off"; ti.spellcheck = false; typing.appendChild(ti);
  m.body.appendChild(typing);
  m.foot.appendChild(el("span", "cmeta", "Only while this window is open. Other remote desktops keep working."));
  m.foot.appendChild(btn("Close", "", () => m.close()));
  const ctx = cv.getContext("2d");
  // Zoom: null is Fit (the whole screen in the window, never enlarged); otherwise screen pixels per CSS pixel.
  let scale = null;
  const fitScale = () => (W && H ? Math.min(1, box.clientWidth / W, box.clientHeight / H) : 1);
  const cur = () => (scale === null ? fitScale() : scale);
  const zoom = btn("Fit", "tiny", () => { setScale(null); cv.focus(); });
  zoom.title = "Back to the whole screen";
  const unzoom = () => { scale = null; cv.style.cssText = ""; box.classList.add("fit"); zoom.textContent = "Fit"; };
  // The screen point under (fx, fy) ends up under (tx, ty), both in page coordinates: the fingers' midpoint stays
  // put. A picture smaller than the window stays centred, as it is at Fit, so zooming in from Fit never jumps.
  function setScale(s, fx, fy, tx = fx, ty = fy) {
    if (!W || !H) return;
    const b = box.getBoundingClientRect(), c = cv.getBoundingClientRect(), old = c.width / W || cur();
    const bx = b.left + box.clientLeft, by = b.top + box.clientTop;
    if (fx === undefined) { fx = tx = bx + box.clientWidth / 2; fy = ty = by + box.clientHeight / 2; }
    const ix = Math.max(0, Math.min(W, (fx - c.left) / old)), iy = Math.max(0, Math.min(H, (fy - c.top) / old));
    if (s === null || s <= fitScale() * 1.01) { unzoom(); return; }
    scale = Math.min(ZOOM_MAX, s);
    box.classList.remove("fit");
    zoom.textContent = Math.round(scale * 100) + "%";
    const cw = W * scale, ch = H * scale;
    const mx = Math.max(0, (box.clientWidth - cw) / 2), my = Math.max(0, (box.clientHeight - ch) / 2);
    Object.assign(cv.style, { width: cw + "px", height: ch + "px", marginLeft: mx + "px", marginTop: my + "px" });
    box.scrollLeft = mx + ix * scale - (tx - bx);
    box.scrollTop = my + iy * scale - (ty - by);
  }
  const step = (f) => setScale(cur() * f);
  box.classList.add("fit");
  const proto = location.protocol === "https:" ? "wss://" : "ws://";
  const ws = new WebSocket(proto + location.host + "/ws/screen"); ws.binaryType = "arraybuffer";
  const q = new ByteQueue(); let stage = "version", W = 0, H = 0, mask = 0, pending = null;
  const send = (arr) => { if (ws.readyState === 1) ws.send(new Uint8Array(arr)); };
  const req = (inc) => send([3, inc ? 1 : 0, 0, 0, 0, 0, W >> 8, W & 255, H >> 8, H & 255]);
  const key = (down, sym) => send([4, down ? 1 : 0, 0, 0, (sym >>> 24) & 255, (sym >> 16) & 255, (sym >> 8) & 255, sym & 255]);
  const tap = (sym) => { key(true, sym); key(false, sym); };
  [["Enter", 0xff0d], ["Tab", 0xff09], ["⌫", 0xff08], ["Esc", 0xff1b]].forEach(([t, s]) => keys.appendChild(btn(t, "tiny", () => { tap(s); cv.focus(); })));
  keys.appendChild(btn("−", "tiny", () => { step(1 / ZOOM_STEP); cv.focus(); })); keys.appendChild(zoom);
  keys.appendChild(btn("+", "tiny", () => { step(ZOOM_STEP); cv.focus(); })); bar.appendChild(keys);
  const sendText = () => { for (const ch of ti.value) { const s = keysymOf(ch); if (s) tap(s); } ti.value = ""; };
  ti.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); sendText(); tap(0xff0d); } e.stopPropagation(); });
  typing.appendChild(btn("Send text", "tiny", sendText));

  function parse() {
    for (;;) {
      if (stage === "version") { const v = q.take(12); if (!v) return; send([..."RFB 003.008\n"].map((c) => c.charCodeAt(0))); stage = "sec"; }
      else if (stage === "sec") { const n = q.peek(1); if (!n || !q.peek(1 + n[0])) return; const t = q.take(1 + n[0]).slice(1);
        if (!t.includes(1)) return fail("The screen asked for a password, which Nightdesk never sets. Close and try again.");
        send([1]); stage = "secres"; }
      else if (stage === "secres") { const r = q.take(4); if (!r) return; if (u32(r, 0) !== 0) return fail("The screen refused the connection.");
        send([1]); stage = "init"; }
      else if (stage === "init") { const h = q.peek(24); if (!h || !q.peek(24 + u32(h, 20))) return; const b = q.take(24 + u32(h, 20));
        W = u16(b, 0); H = u16(b, 2); cv.width = W; cv.height = H; unzoom();
        stat.textContent = "Display " + new TextDecoder().decode(b.subarray(24)) + " · " + W + "×" + H;
        // 32 bits, little-endian, red in the lowest byte: the bytes land as R,G,B,x.
        send([0, 0, 0, 0, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 0, 8, 16, 0, 0, 0]);
        send([2, 0, 0, 3, 0, 0, 0, 1, 0, 0, 0, 0, 0xff, 0xff, 0xff, 0x21]);   // CopyRect, Raw, DesktopSize
        req(false); stage = "msg"; cv.focus(); }
      else if (stage === "msg") { if (pending) { if (!rect()) return; continue; }
        const t = q.peek(1); if (!t) return;
        if (t[0] === 0) { const h = q.take(4); if (!h) return; pending = { n: u16(h, 2), hdr: null }; if (!pending.n) { pending = null; req(true); } }
        else if (t[0] === 1) { const h = q.peek(6); if (!h || !q.peek(6 + 6 * u16(h, 4))) return; q.take(6 + 6 * u16(h, 4)); }
        else if (t[0] === 2) q.take(1);
        else if (t[0] === 3) { const h = q.peek(8); if (!h || !q.peek(8 + u32(h, 4))) return; q.take(8 + u32(h, 4)); }
        else return fail("The screen sent something this viewer does not understand (" + t[0] + ").");
      } else return;
    }
  }
  function rect() {   // one rectangle of the update in progress; false if more bytes are needed
    if (!pending.hdr) { const h = q.take(12); if (!h) return false; pending.hdr = { x: u16(h, 0), y: u16(h, 2), w: u16(h, 4), h: u16(h, 6), e: s32(h, 8) }; }
    const r = pending.hdr;
    if (r.e === 0) { const n = r.w * r.h * 4; const d = q.take(n); if (!d) return false;
      if (n) { for (let i = 3; i < n; i += 4) d[i] = 255; ctx.putImageData(new ImageData(new Uint8ClampedArray(d.buffer, d.byteOffset, n), r.w, r.h), r.x, r.y); } }
    else if (r.e === 1) { const d = q.take(4); if (!d) return false; ctx.drawImage(cv, u16(d, 0), u16(d, 2), r.w, r.h, r.x, r.y, r.w, r.h); }
    else if (r.e === -223) { W = r.w; H = r.h; cv.width = W; cv.height = H; unzoom(); }   // a new size: back to Fit
    else { fail("The screen used an encoding this viewer does not ask for (" + r.e + ")."); return false; }
    pending.hdr = null; pending.n -= 1;
    if (!pending.n) { pending = null; req(true); }
    return true;
  }
  let failed = false;
  function fail(text) { failed = true; stat.textContent = text; stat.className = "err"; try { ws.close(); } catch (_) {} }
  ws.onmessage = (e) => { if (typeof e.data === "string") { try { fail(JSON.parse(e.data).error || "Closed."); } catch (_) { fail("Closed."); } return; } q.push(e.data); parse(); };
  ws.onclose = () => { if (!failed) { stat.textContent = "Closed."; stat.className = "cmeta"; } };
  // A zoomed picture follows the window when it changes size (a phone turned round): same zoom, same centre.
  const resized = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (scale !== null) setScale(scale); }) : null;
  if (resized) resized.observe(box);
  m.onclose = () => { unhold(); if (resized) resized.disconnect(); try { ws.close(); } catch (_) {} };

  const pos = (e) => { const r = cv.getBoundingClientRect(); return [Math.max(0, Math.min(W - 1, Math.round((e.clientX - r.left) * W / r.width))),
    Math.max(0, Math.min(H - 1, Math.round((e.clientY - r.top) * H / r.height)))]; };
  const ptr = (e, m2) => { const [x, y] = pos(e); send([5, m2, x >> 8, x & 255, y >> 8, y & 255]); };
  const bit = (b) => (b === 0 ? 1 : b === 1 ? 2 : b === 2 ? 4 : 0);
  // A mouse or pen goes straight to the screen. A finger is read as a gesture first: a tap clicks; a drag pans the
  // picture when zoomed in, and drags on the screen at Fit; two fingers pinch to zoom and move the picture. Fingers
  // are read on the whole box, so a pinch works when one lands on the black around a small picture.
  const touches = new Map(); let g = null, hold = 0;
  const unhold = () => { clearTimeout(hold); hold = 0; };
  // A finger held still is a press held down (a "press and hold" check): after HOLD_MS it becomes a drag.
  const startHold = () => { unhold(); if (!onPicture(g.x, g.y)) return;
    hold = setTimeout(() => { hold = 0; if (g && g.kind === "tap" && touches.size === 1) { g.kind = "drag"; mask = 1; ptr(at(g), 1); } }, HOLD_MS); };
  const mid = () => { const [a, b] = [...touches.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) || 1 }; };
  const onPicture = (x, y) => { const r = cv.getBoundingClientRect(); return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; };
  const at = (t) => ({ clientX: t.x, clientY: t.y });
  box.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch") { if (e.target !== cv) return; cv.focus(); e.preventDefault(); mask |= bit(e.button); ptr(e, mask); return; }
    cv.focus(); e.preventDefault();
    touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (touches.size === 1) { g = { kind: "tap", x: e.clientX, y: e.clientY }; startHold(); }
    else if (touches.size === 2) {
      unhold();
      if (g && g.kind === "drag") {            // the drag ends where the first finger is, not where the second landed
        mask = 0; ptr(at([...touches].find(([id]) => id !== e.pointerId)[1]), 0);
      }
      const m2 = mid(); g = { kind: "pinch", s0: cur(), d0: m2.d, x: m2.x, y: m2.y };
    }
  });
  box.addEventListener("pointermove", (e) => {
    if (e.pointerType !== "touch") { if (e.target === cv && (e.pointerType === "mouse" || mask)) ptr(e, mask); return; }
    const t = touches.get(e.pointerId); if (!t || !g) return;
    t.x = e.clientX; t.y = e.clientY;
    if (g.kind === "tap" && Math.hypot(e.clientX - g.x, e.clientY - g.y) > TAP_SLOP) {
      unhold();
      // a pan scrolls by the finger's whole movement from its start, so rounding never adds up
      if (scale !== null) Object.assign(g, { kind: "pan", sl: box.scrollLeft, st: box.scrollTop, px: e.clientX, py: e.clientY });
      else if (onPicture(g.x, g.y)) { g.kind = "drag"; mask = 1; ptr({ clientX: g.x, clientY: g.y }, 1); }
      else g.kind = "done";
    }
    if (g.kind === "pan") { box.scrollLeft = g.sl - (e.clientX - g.px); box.scrollTop = g.st - (e.clientY - g.py); }
    else if (g.kind === "drag") ptr(e, 1);
    else if (g.kind === "pinch" && touches.size === 2) {   // scaled from the pinch's start, so slow pinches add up
      const m2 = mid(); setScale(g.s0 * m2.d / g.d0, g.x, g.y, m2.x, m2.y); g.x = m2.x; g.y = m2.y;
    }
  });
  const lift = (e, cancelled) => {
    if (e.pointerType !== "touch") { if (e.target !== cv && !mask) return; if (cancelled) mask = 0; else mask &= ~bit(e.button); ptr(e, mask); return; }
    if (!touches.delete(e.pointerId) || !g) return;
    unhold();
    if (g.kind === "tap" && !cancelled && onPicture(e.clientX, e.clientY)) { ptr(e, 1); ptr(e, 0); }
    else if (g.kind === "drag") { mask = 0; ptr(e, 0); }
    g = touches.size ? { kind: "done" } : null;            // a pinch ends when every finger is up
  };
  box.addEventListener("pointerup", (e) => lift(e, false));
  box.addEventListener("pointercancel", (e) => lift(e, true));
  cv.addEventListener("contextmenu", (e) => e.preventDefault());
  box.addEventListener("wheel", (e) => {
    if (e.ctrlKey) {                       // a trackpad pinch, or Ctrl+wheel: about the pointer, by how far it moved
      e.preventDefault();
      const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
      setScale(cur() * Math.min(ZOOM_STEP, Math.max(1 / ZOOM_STEP, Math.exp(-dy / 100))), e.clientX, e.clientY);
      return;
    }
    if (e.target !== cv) return;
    e.preventDefault();
    const b = e.deltaY < 0 ? 8 : 16; ptr(e, mask | b); ptr(e, mask);
  }, { passive: false });
  // Keys go to the screen, Escape included, while the picture has the focus.
  const kd = (down) => (e) => { const s = keysymOf(e.key); if (s === null) return; key(down, s); e.preventDefault(); e.stopPropagation(); };
  cv.addEventListener("keydown", kd(true)); cv.addEventListener("keyup", kd(false));
  cv.addEventListener("blur", () => { [0xffe1, 0xffe3, 0xffe9, 0xffe7].forEach((s) => key(false, s)); });
}
