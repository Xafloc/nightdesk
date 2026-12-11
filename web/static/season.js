// Seasons: 8-bit scenes in the masthead sky and on the street in front of the Night Office.
// Every sprite is drawn here, pixel by pixel, as rows of characters; nothing is copied art.
// A season is chosen from the date (theme.js, T.season) or picked in Admin, Look.
"use strict";

const Pixel = {
  PAL: {
    k: "#1b1b1f", x: "#0e0e10", w: "#f4f4f0", m: "#c9c9c9", n: "#8d8d94", N: "#55555c",
    r: "#e0262e", R: "#8e1418", p: "#ff7fb3", P: "#c2185b", o: "#ff8a1e", O: "#c4560f",
    y: "#ffd23f", Y: "#c99a00", g: "#35b04f", G: "#1d6b2e", u: "#3d7bff", c: "#7fd6ff",
    b: "#8a5428", B: "#4e2e14", s: "#f2c29b", e: "#efe3cf", v: "#9b5cff", d: "#c08850", a: "#efe3cf",
  },
  // frames: an array of frames, each an array of strings of equal-ish width ('.' is clear).
  sheet(frames, recolour) {
    const pal = Object.assign({}, Pixel.PAL);   // a recolour maps a letter to another letter (or a colour)
    Object.entries(recolour || {}).forEach(([k, v]) => { pal[k] = Pixel.PAL[v] || v; });
    const h = Math.max(...frames.map((f) => f.length)), w = Math.max(...frames.flat().map((r) => r.length));
    const cv = document.createElement("canvas"); cv.width = w * frames.length; cv.height = h;
    const ctx = cv.getContext("2d");
    frames.forEach((f, i) => f.forEach((row, y) => [...row].forEach((ch, x) => {
      const c = pal[ch]; if (!c) return; ctx.fillStyle = c; ctx.fillRect(i * w + x, y + (h - f.length), 1, 1); })));
    return { url: cv.toDataURL(), w, h, n: frames.length };
  },
  // Side by side, bottom-aligned, with gaps between: a team pulled by its reins.
  join(parts, gap, rein) {
    const h = Math.max(...parts.map((p) => p.length)); const out = Array.from({ length: h }, () => "");
    parts.forEach((p, i) => { const w = Math.max(...p.map((r) => r.length));
      for (let y = 0; y < h; y++) { const row = p[y - (h - p.length)] || ""; out[y] += row.padEnd(w, ".");
        if (i < parts.length - 1) out[y] += (rein !== undefined && y === rein ? "y" : ".").repeat(gap); } });
    return out;
  },
  swap(frame, map) { return frame.map((r) => [...r].map((c) => map[c] || c).join("")); },
  // A sprite element: frames step in place; scale is whole pixels.
  el(sheet, scale, cls, frameTime) {
    const d = document.createElement("i"); d.className = "px " + (cls || "");
    const W = sheet.w * scale, H = sheet.h * scale;
    d.style.cssText = "width:" + W + "px;height:" + H + "px;background-image:url(" + sheet.url + ");background-size:" + (W * sheet.n) + "px " + H
      + "px;--sw:" + (W * sheet.n) + "px;--n:" + sheet.n + ";--ft:" + ((frameTime || 0.32) * sheet.n).toFixed(2) + "s";
    if (sheet.n > 1) d.classList.add("frames");
    return d;
  },
};

// ---- the sprites -------------------------------------------------------------------------
const S = {};
S.santa = [[
  "......w.............",
  ".....rrw............",
  "....rrrr............",
  "...wwwwww...........",
  "...ssksss...........",
  "..wwwwwwww..........",
  "y.rwwwwwwrs.......y.",
  "yRrrrrrrrrrrrrrrrRy.",
  "yRrrrrryyyyyyrrrrRy.",
  ".RRrrrrrrrrrrrrrRR..",
  "..RRRRRRRRRRRRRRR...",
  "y.n..n........n..nyy",
  "yyyyyyyyyyyyyyyyyy..",
]];
S.santa.push(Pixel.swap(S.santa[0], {}).map((r, i) => (i === 4 ? "...ssksss.s........." : i === 5 ? "..wwwwwwwws........." : r)));
const DEER_A = [
  "..........a.a.a.",
  "...........aaa..",
  "...........dddd.",
  "...........dkddB",
  "..ddddddddddd...",
  ".deeeeeeeeddd...",
  ".dddddddddd.....",
  "..dd.....dd.....",
  ".d..d...d..d....",
];
const DEER_B = DEER_A.slice(0, 7).concat(["...dd...dd......", "...dd...dd......"]);
S.team = [0, 1].map((i) => Pixel.join([S.santa[i], i ? DEER_B : DEER_A, Pixel.swap(i ? DEER_A : DEER_B, { B: "r" })], 3, 6));
S.flake = [["w.w.w", ".www.", "wwwww", ".www.", "w.w.w"]];
S.tree = [[
  ".....y.....", "....yyy....", ".....g.....", "....ggg....", "...gGrgg...", "....ggg....", "...ggugg...",
  "..gGgggyg..", "...ggggg...", "..ggrgGgg..", ".gggggggug.", "ggGgygggGgg", ".....b.....", "....bbb....",
]];
S.tree.push(Pixel.swap(S.tree[0], { r: "y", y: "u", u: "r" }));
S.present = [["..y.y..", "...y...", "rrryrrr", "rrryrrr", "yyyyyyy", "rrryrrr", "rrryrrr"]];
S.snowman = [[
  "...xxx...", "...xxx...", "..xxxxx..", "...www...", "..wkwkw..", "..wwoow..", "...www...",
  "..wwwww..", "bwwwkwwwb", "..wwkww..", ".wwwwwww.", ".wwwkwww.", "..wwwww..",
]];
S.penguin = [
  ["..NNNN..", ".NNNNNN.", ".NwkwkN.", ".NwwowN.", "NNwwwwNN", "NNwwwwNN", ".NwwwwN.", ".NwwwwN.", "..NNNN..", ".oo..oo."],
  ["..NNNN..", ".NNNNNN.", ".NwkwkN.", ".NwwowN.", "NNwwwwNN", "NNwwwwNN", ".NwwwwN.", ".NwwwwN.", "..NNNN..", "..oo.oo."],
];
S.heart = [[".rr.rr.", "rrrrrrr", "rrrrrrr", ".rrrrr.", "..rrr..", "...r..."]];
S.shamrock = [[".gg.gg.", "ggggggg", ".ggggg.", "..ggg..", ".gg.gg.", "...G...", "....G.."]];
S.gold = [["..yyyyy..", ".yyYyyyy.", "xxxxxxxxx", ".xxxxxxx.", "xxxxxxxxx", "xxxxxxxxx", ".xxxxxxx.", "..xxxxx.."]];
S.bunny = [
  ["..w.w......", "..p.p......", "..w.w......", ".wwww......", "wwkww......", "wwwwwwww...", ".wwwwwwwww.", ".wwwwwwwwww", "..wwwwwwww.", "..ww...ww.."],
  ["..w.w......", "..p.p......", ".wwww......", "wwkww......", "wwwwwwww...", ".wwwwwwwww.", ".wwwwwwwwww", "..wwwwwwww.", ".ww.....ww.", "..........."],
];
S.egg = [[".ppp.", "ppppp", "yyyyy", "ppppp", "uuuuu", "ppppp", ".ppp."]];
S.petal = [[".p.", "pPp", ".p."]];
S.sun = [[
  "......y......", "..y...y...y..", "...yyyyyyy...", "..yyyyyyyyy..", "..yxxxyxxxy..", "yyyxxxxxxxyyy",
  "..yyyyyyyyy..", "..yyyyrrryy..", "...yyyyyyy...", "..y...y...y..", "......y......",
]];
S.crab = [
  ["r.r.....r.r", ".r.......r.", "..rrrrrrr..", ".rrkrrrkrr.", "rrrrrrrrrrr", ".r.r...r.r.", "r...r.r...r"],
  ["r.r.....r.r", ".r.......r.", "..rrrrrrr..", ".rrkrrrkrr.", "rrrrrrrrrrr", ".r.r...r.r.", ".r.r...r.r."],
];
S.leaf = [["....oo", "..oooo", ".ooOoo", "oooOo.", "oOoo..", "b....."]];
S.bat = [
  ["N.........N", "NN..N.N..NN", "NNNNrNrNNNN", ".NNNNNNNNN.", "....NNN...."],
  ["....N.N....", "...NrNrN...", ".NNNNNNNNN.", "NN.NNNNN.NN", "N...NNN...N"],
];
S.pumpkin = [[
  ".....G.....", "....GG.....", ".oooooooo..", "ooOoooOoooo", "oyyoooyyooo", "ooooOoooooo", "oyyyyyyyyoo", "ooyoyoyoooo", ".ooooooooo.",
]];
S.pumpkin.push(Pixel.swap(S.pumpkin[0], { y: "Y" }));
S.ghost = [
  ["..wwwww..", ".wwwwwww.", "wwkwwwkww", "wwkwwwkww", "wwwwwwwww", "wwwwkwwww", "wwwwwwwww", "wwwwwwwww", "w.ww.ww.w"],
  ["..wwwww..", ".wwwwwww.", "wwkwwwkww", "wwkwwwkww", "wwwwwwwww", "wwwwkwwww", "wwwwwwwww", "wwwwwwwww", ".ww.ww.ww"],
];
S.turkey = [
  ["..rOoyOr.....", ".OoyroOyrO...", "OoyrO...oyO..", "Oyr......Oo..", "Oo....bb..O..", "O....bkbb....", ".....bbbo....",
   "....bbbbr....", "...bbbbbb....", "...bbbbbb....", "....bbbb.....", "....o..o....."],
  ["..rOoyOr.....", ".OoyroOyrO...", "OoyrO...oyO..", "Oyr......Oo..", "Oo....bb..O..", "O....bkbb....", ".....bbbo....",
   "....bbbbr....", "...bbbbbb....", "...bbbbbb....", "....bbbb.....", "...o....o...."],
];
S.confetti = [["yy", "yy"]];

// ---- the seasons ---------------------------------------------------------------------------
// sky: things that cross the masthead. fall: things that drift down (rise: drift up). street:
// things that walk along the street in front of the building. deco: things that stand still.
const SEASONS = {
  christmas: { label: "Christmas", roof: "snow", lights: true,
    sky: [{ s: "team", scale: 2, dur: 26, y: 14 }],
    fall: { s: "flake", n: 16, scale: 2 },
    deco: [{ s: "tree", scale: 3, at: "left" }, { s: "present", scale: 3, at: "left2" }, { s: "present", scale: 2, at: "left3", re: { r: "u", y: "w" } }],
    street: [{ s: "snowman", scale: 2, still: 0.62 }, { s: "penguin", scale: 2, dur: 34 }] },
  newyear: { label: "New Year", fireworks: ["y", "w", "c", "p", "v", "o"], fall: { s: "confetti", n: 22, scale: 2, multi: true } },
  winter: { label: "Winter", roof: "snow", fall: { s: "flake", n: 18, scale: 2 }, street: [{ s: "penguin", scale: 2, dur: 30 }, { s: "snowman", scale: 2, still: 0.8 }] },
  valentine: { label: "Valentine's", rise: { s: "heart", n: 12, scale: 2, multi: [{}, { r: "p" }, { r: "P" }] } },
  stpatrick: { label: "St Patrick's", fall: { s: "shamrock", n: 12, scale: 2 }, deco: [{ s: "gold", scale: 3, at: "left" }] },
  spring: { label: "Spring", fall: { s: "petal", n: 16, scale: 2 }, street: [{ s: "bunny", scale: 2, dur: 24, hop: true }],
    deco: [{ s: "egg", scale: 3, at: "left" }, { s: "egg", scale: 3, at: "left2", re: { p: "c", u: "g", y: "w" } }] },
  july4: { label: "Fourth of July", fireworks: ["r", "w", "u"], fall: { s: "confetti", n: 14, scale: 2, multi: [{ y: "r" }, { y: "w" }, { y: "u" }] } },
  summer: { label: "Summer", deco: [{ s: "sun", scale: 3, at: "right", spin: true }], street: [{ s: "crab", scale: 2, dur: 40, side: true }] },
  autumn: { label: "Autumn", fall: { s: "leaf", n: 16, scale: 2, multi: [{}, { o: "r", O: "R" }, { o: "y", O: "Y" }, { o: "b", O: "B" }] } },
  halloween: { label: "Halloween", sky: [{ s: "bat", scale: 2, dur: 14, y: 20, n: 3, wobble: true }, { s: "ghost", scale: 2, dur: 30, y: 40, float: true }],
    deco: [{ s: "pumpkin", scale: 3, at: "left" }], street: [{ s: "pumpkin", scale: 2, still: 0.8 }] },
  thanksgiving: { label: "Thanksgiving", fall: { s: "leaf", n: 12, scale: 2, multi: [{}, { o: "r", O: "R" }, { o: "y", O: "Y" }] },
    street: [{ s: "turkey", scale: 2, dur: 32 }] },
};
window.NIGHTDESK_SEASONS = SEASONS;
window.Pixel = Pixel;   // floor.js draws its people with it

const Season = {
  timer: null,
  draw() {
    const root = document.documentElement, id = root.dataset.season, def = SEASONS[id];
    const sky = document.querySelector(".masthead"), street = document.getElementById("street");
    document.querySelectorAll(".season, .walkers, .lights").forEach((n) => n.remove());
    const tower = document.getElementById("tower"); if (tower) tower.dataset.roof = def && def.roof ? def.roof : "";
    clearInterval(Season.timer); Season.timer = null;
    if (!def) return;
    const motion = root.dataset.motion, lively = motion === "lively", still = motion === "off";
    const box = document.createElement("div"); box.className = "season " + id; box.setAttribute("aria-hidden", "true");
    const sheets = {}; const sheet = (k, re) => { const key = k + JSON.stringify(re || {}); return sheets[key] || (sheets[key] = Pixel.sheet(S[k], re)); };
    const R = Math.random;
    (def.deco || []).forEach((d) => { const e = Pixel.el(sheet(d.s, d.re), d.scale, "deco at-" + d.at + (d.spin ? " spin" : "")); box.appendChild(e); });
    if (!still) {
      const big = innerWidth > 820 ? 1 : 0;   // whole pixels only: one size up on a wide screen
      (def.sky || []).forEach((a) => { for (let i = 0; i < (a.n || 1); i++) {
        const e = Pixel.el(sheet(a.s), a.scale + big, "fly" + (a.wobble ? " wobble" : "") + (a.float ? " floaty" : ""), a.s === "team" ? 0.22 : 0.18);
        e.style.setProperty("--y", (a.y + i * 14 + R() * 10).toFixed(0) + "%"); e.style.setProperty("--d", (a.dur * (0.85 + R() * 0.3)).toFixed(1) + "s");
        e.style.setProperty("--delay", "-" + (R() * a.dur).toFixed(1) + "s"); box.appendChild(e); } });
      const drift = def.fall || def.rise;
      if (drift) { const n = Math.round(drift.n * (lively ? 1.8 : 1));
        const multi = drift.multi === true ? ["y", "p", "c", "g", "v", "o"].map((c) => ({ y: c })) : drift.multi;
        for (let i = 0; i < n; i++) {
          const re = multi ? multi[i % multi.length] : null;
          const e = Pixel.el(sheet(drift.s, re), drift.scale, def.rise ? "rise" : "fall");
          e.style.cssText += ";--x:" + (R() * 100).toFixed(1) + "%;--d:" + (7 + R() * 9).toFixed(1) + "s;--delay:-" + (R() * 16).toFixed(1)
            + "s;--drift:" + ((R() - 0.5) * 60).toFixed(0) + "px;--spin:" + ((R() - 0.5) * 540).toFixed(0) + "deg;--o:" + (0.55 + R() * 0.4).toFixed(2);
          box.appendChild(e); } }
      if (def.fireworks && !document.hidden) {
        const burst = () => { if (document.hidden || !box.isConnected) return;
          const f = document.createElement("div"); f.className = "fw"; f.style.left = (8 + R() * 84).toFixed(1) + "%"; f.style.top = (15 + R() * 45).toFixed(1) + "%";
          const col = Pixel.PAL[def.fireworks[Math.floor(R() * def.fireworks.length)]];
          for (let i = 0; i < 16; i++) { const a = (i / 16) * Math.PI * 2, d = 26 + R() * 18, sp = document.createElement("i");
            sp.style.cssText = "--dx:" + (Math.cos(a) * d).toFixed(0) + "px;--dy:" + (Math.sin(a) * d).toFixed(0) + "px;background:" + col; f.appendChild(sp); }
          box.appendChild(f); setTimeout(() => f.remove(), 1500); };
        Season.timer = setInterval(burst, lively ? 700 : 1400); burst(); }
    }
    if (def.lights) { const l = document.createElement("div"); l.className = "lights"; l.setAttribute("aria-hidden", "true");
      const cols = ["r", "g", "y", "u", "p"].map((c) => Pixel.PAL[c]);
      for (let i = 0; i < 60; i++) { const b = document.createElement("i"); b.style.setProperty("--c", cols[i % cols.length]); b.style.setProperty("--i", i % 5); l.appendChild(b); }
      sky.appendChild(l); }
    sky.prepend(box);
    if (street && def.street) { const w = document.createElement("div"); w.className = "walkers"; w.setAttribute("aria-hidden", "true");
      def.street.forEach((a) => { const e = Pixel.el(sheet(a.s), a.scale, a.still !== undefined ? "stand" : "walk" + (a.hop ? " hop" : "") + (a.side ? " side" : ""), a.hop ? 0.3 : 0.25);
        if (a.still !== undefined) e.style.left = (a.still * 100).toFixed(0) + "%";
        else { e.style.setProperty("--d", a.dur + "s"); e.style.setProperty("--delay", "-" + (R() * a.dur).toFixed(1) + "s"); }
        if (still && a.still === undefined) e.style.left = (20 + R() * 60).toFixed(0) + "%";
        w.appendChild(e); });
      street.appendChild(w); }
  },
};
window.Season = Season;
Season.draw();
