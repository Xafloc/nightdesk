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
    t: "#22b8a6", l: "#9be83a", i: "#24345e", z: "#e3c48a", h: "#ff3cac",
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
  // n copies heaped: up to six along the bottom, one fewer on each row above, each in its own recolour
  // and a step out of time with its neighbours, so the heap wriggles.
  pile(frames, n, looks) {
    const one = frames[0], w = Math.max(...one.map((r) => r.length)), h = one.length, slots = [];
    for (let row = 0, left = n; left > 0; row++) { const k = Math.min(left, Math.max(1, 6 - row)); for (let i = 0; i < k; i++) slots.push([row, i, k]); left -= k; }
    const W = 6 * (w - 1) + 1, H = h + slots[slots.length - 1][0] * (h - 1);
    return frames.map((_, fi) => { const g = Array.from({ length: H }, () => Array(W).fill("."));
      slots.forEach(([row, i, k], j) => { const x0 = Math.floor((W - (k * (w - 1) + 1)) / 2) + i * (w - 1), y0 = H - h - row * (h - 1);
        Pixel.swap(frames[(fi + j) % frames.length], (looks || [{}])[j % (looks || [{}]).length])
          .forEach((r, y) => [...r].forEach((c, x) => { if (c !== ".") g[y0 + y][x0 + x] = c; })); });
      return g.map((r) => r.join("")); });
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

// ---- the starwars sprites ------------------------------------------------------------------
// All letters are in Pixel.PAL. Grey: w (white) m n N k x i. Blue: u c i. Red: r R. Green: g G.
// Brown: b B d. Skin: s. The ships are symmetric where the real ones are, and fly nose to the right.
S.tiefighter = [
  ["...m.................m...", "..mnm...............mnm..", ".mNnNm.............mNnNm.", "mNNnNNm....nnn....mNNnNNm", "mnNnNnm...nmmmn...mnNnNnm", "mNnnnNmnnnmkkkmnnnmNnnnNm", "mnnnnnmmmnmkNkmnmmmnnnnnm", "mNnnnNmnnnmkkkmnnnmNnnnNm", "mnNnNnm...nmmmn...mnNnNnm", "mNNnNNm....nnn....mNNnNNm", ".mNnNm.............mNnNm.", "..mnm...............mnm..", "...m.................m..."],
];
S.xwing = [
  ["......nnnnnnnnnnnnnnnnw.......", ".....mmmmrrmm.................", ".....mmmmrrmm.................", ".rNNNmmmmrrmm.................", ".rNNNnnnnnnnn.................", "...mmmmmmmmmmmmmmmrrrrrm......", "...wwwwwwwwwwwkkkwwwwwwwwwwm..", "...mmmmmmmmmmmmmmmmmmmmm......", ".rNNNnnnnnnnn.................", ".rNNNmmmmrrmm.................", ".....mmmmrrmm.................", ".....mmmmrrmm.................", "......nnnnnnnnnnnnnnnnw......."],
  ["......nnnnnnnnnnnnnnnnw.......", ".....mmmmrrmm.................", ".....mmmmrrmm.................", ".oNNNmmmmrrmm.................", ".oNNNnnnnnnnn.................", "...mmmmmmmmmmmmmmmrrrrrm......", "...wwwwwwwwwwwkkkwwwwwwwwwwm..", "...mmmmmmmmmmmmmmmmmmmmm......", ".oNNNnnnnnnnn.................", ".oNNNmmmmrrmm.................", ".....mmmmrrmm.................", ".....mmmmrrmm.................", "......nnnnnnnnnnnnnnnnw......."],
];
S.droid = [
  ["..mmmm..", ".mwuuwm.", ".mwkwwm.", "mmmmmmmm", "wwuuuwww", "wuwwwuwu", "wuuuwwwu", "wwwwuwww", "wuwwwuwu", "wwuuuwww", ".mm..mm.", "mmm..mmm"],
  ["..mmmm..", ".mwuuwm.", ".mwwkwm.", "mmmmmmmm", "wwuuuwww", "wuwwwuwu", "wuuuwwwu", "wwwwuwww", "wuwwwuwu", "wwuuuwww", ".mm..mm.", "mmm..mmm"],
];
// A TIE chasing an X-wing, green bolts between them.
const BOLTS = ["ggg....ggg....", "...ggg....ggg."].map((b) => Array.from({ length: 13 }, (_, y) => (y === 6 ? b : "..............")));
S.chase = [0, 1].map((i) => Pixel.join([S.tiefighter[0], BOLTS[i], S.xwing[i]], 2));
// The Falcon from above, nose to the right, a TIE on its tail. The engine band pulses.
S.falcon = [
  ["...............................", "........nnnnnnn................", "......nnnmmmmmnnn..............", ".....nnwwwmmmmmmnn.............", "....ucmwnwnnnnmmmnnnnnnnnnn....", "...ucmmnnmmmmmnnmmmmmmmmmmmn...", "..ucmmnnmmmmmmmnnmmmmmmmnmmm...", "..ucmmnmmmmmmmmmnmmmmmmmmmmn...", "..ucmnmmmmmNmmmmmnnnnnnnnnn....", ".ucmmnmmmmNNNmmmNNNNN..........", ".ucmmnmmmNNkNNmmNNNNN..........", ".ucmmnmmmmNNNmmmNNNNN..........", "..ucmnmmmmmNmmmmmnnnnnnnnnn....", "..ucmmnmmmmmmmmmnmmmmmmmmmmn...", "..ucmmnnmmmmmmmnnmmmmmnmmnmm...", "...ucmmnnmmmmmnnmmmmmmmmmmmn...", "....ucmmmnnnnnmmmnnnnnnnnnn....", ".....nnmmmmmmmmmnn....nn.......", "......nnnmmmmmmmmmmmmmccn......", "........nnnnnnnnnnnnnnicn......", "......................nn......."],
  ["...............................", "........nnnnnnn................", "......nnnmmmmmnnn..............", ".....nnwwwmmmmmmnn.............", "....cwmwnwnnnnmmmnnnnnnnnnn....", "...cwmmnnmmmmmnnmmmmmmmmmmmn...", "..cwmmnnmmmmmmmnnmmmmmmmnmmm...", "..cwmmnmmmmmmmmmnmmmmmmmmmmn...", "..cwmnmmmmmNmmmmmnnnnnnnnnn....", ".cwmmnmmmmNNNmmmNNNNN..........", ".cwmmnmmmNNkNNmmNNNNN..........", ".cwmmnmmmmNNNmmmNNNNN..........", "..cwmnmmmmmNmmmmmnnnnnnnnnn....", "..cwmmnmmmmmmmmmnmmmmmmmmmmn...", "..cwmmnnmmmmmmmnnmmmmmnmmnmm...", "...cwmmnnmmmmmnnmmmmmmmmmmmn...", "....cwmmmnnnnnmmmnnnnnnnnnn....", ".....nnmmmmmmmmmnn....nn.......", "......nnnmmmmmmmmmmmmmccn......", "........nnnnnnnnnnnnnnicn......", "......................nn......."],
];
S.escape = [0, 1].map((i) => Pixel.join([S.tiefighter[0], BOLTS[i], S.falcon[i]], 2));
S.deathstar = [
  ["......wwwmm......", "....wwwwmmmmm....", "...wwwwmmmmmmm...", "..wwwNNmmmnmmmm..", ".wwwNknNmmmmmmmn.", ".wwwNnnNmmmmnmnn.", "wwwmmNNmmmmmmnnnn", "wwmmmmmmmmmmnnnnn", "NNNNNNNNNNNNNNNNN", "mmmmmmmmmmnnnnnnn", "mmmmmmmmmnnnnnnnN", ".mmnmmmmnnnnnnnN.", ".mmmmmmnnnnnnnNN.", "..mmmmnnnnnnnNN..", "...mmnnnnnnnNN...", "....nnnnnnnNN....", "......nnnnN......"],
];
S.stormtrooper = [
  ["....wwwww...", "...wwwwwww..", "...wkkwkkw..", "...wwwnwww..", "....wkkkw...", ".....kkk....", "...wwwwwww..", "..wwkkkkkww.", "..wkwwwwwkw.", "..w.kkkkk.w.", "....ww.ww...", "....ww.ww...", "....kk.kk...", "...www.www.."],
  ["....wwwww...", "...wwwwwww..", "...wkkwkkw..", "...wwwnwww..", "....wkkkw...", ".....kkk....", "...wwwwwww..", "..wwkkkkkww.", "..wkwwwwwkw.", "..w.kkkkk.w.", "....ww.ww...", "...ww...ww..", "...kk...kk..", "..www...www."],
];
// Luke and Vader duel: apart, a high clash, apart, a middle clash, apart, a low one.
S.duel = [
  ["...........c.r....NNNN...", "...zzzz....c.r...NkkkkN..", "..zzzzzz..c...r.Nkkkkkkk.", "..zzssss..c...r.kNNkNNkk.", "..zssksk..c...r.kkkNkkkk.", "...ssss...c...rNkkNnNkkkN", "..eeeee..n.....n.kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee........NkkrgukkN", "..BBBBB.........NkkkkkkkN", "..eeeee.........NkNNNNkkN", "..ee.ee.........NkkkkkkkN", "..ee.ee........Nkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
  ["..................NNNN...", "...zzzz...r...c..NkkkkN..", "..zzzzzz...y.c..Nkkkkkkk.", "..zzssss....w...kNNkNNkk.", "..zssksk....wy..kkkNkkkk.", "...ssss....c.r.NkkNnNkkkN", "..eeeee...n...n..kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee........NkkrgukkN", "..BBBBB.........NkkkkkkkN", "..eeeee.........NkNNNNkkN", "..ee.ee.........NkkkkkkkN", "..ee.ee........Nkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
  ["...........c.r....NNNN...", "...zzzz....c.r...NkkkkN..", "..zzzzzz..c...r.Nkkkkkkk.", "..zzssss..c...r.kNNkNNkk.", "..zssksk..c...r.kkkNkkkk.", "...ssss...c...rNkkNnNkkkN", "..eeeee..n.....n.kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee........NkkrgukkN", "..BBBBB.........NkkkkkkkN", "..eeeee.........NkNNNNkkN", "..ee.ee.........NkkkkkkkN", "..ee.ee........Nkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
  ["..................NNNN...", "...zzzz..........NkkkkN..", "..zzzzzz........Nkkkkkkk.", "..zzssss.r.....ckNNkNNkk.", "..zssksk..ry.cc.kkkNkkkk.", "...ssss.....w..NkkNnNkkkN", "..eeeee...nc.yn..kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee........NkkrgukkN", "..BBBBB.........NkkkkkkkN", "..eeeee.........NkNNNNkkN", "..ee.ee.........NkkkkkkkN", "..ee.ee........Nkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
  ["...........c.r....NNNN...", "...zzzz....c.r...NkkkkN..", "..zzzzzz..c...r.Nkkkkkkk.", "..zzssss..c...r.kNNkNNkk.", "..zssksk..c...r.kkkNkkkk.", "...ssss...c...rNkkNnNkkkN", "..eeeee..n.....n.kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee........NkkrgukkN", "..BBBBB.........NkkkkkkkN", "..eeeee.........NkNNNNkkN", "..ee.ee.........NkkkkkkkN", "..ee.ee........Nkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
  ["..................NNNN...", "...zzzz..........NkkkkN..", "..zzzzzz........Nkkkkkkk.", "..zzssss........kNNkNNkk.", "..zssksk........kkkNkkkk.", "...ssss........NkkNnNkkkN", "..eeeee..........kkNkkk..", ".eeeeeeess.....kkkkkkkkkN", ".eeeeeee..n...n.NkkrgukkN", "..BBBBB....y.r..NkkkkkkkN", "..eeeee.....w...NkNNNNkkN", "..ee.ee....r.y..NkkkkkkkN", "..ee.ee...r...cNkkk.kkkkN", ".BBB.BBB.......Nkk..kkkkN"],
];
S.walker = [
  ["....NNN......", "...NNNNN.....", "...mmmmm.....", "..mmmmmmmmm..", ".mmmmmmmmmmm.", "mmmmmmmmmmmmm", "mNNNNNNNNNNNm", ".mmmmmmmmmmm.", ".mmmmmmmmmm..", "..mm...mmm...", "..mm...mmm...", ".mmm.mmmmm...", ".mmm.mmmmm...", "mmmm.mmmmm...", "mmmm.mmmmm...", "mmmm.mmmmm..."],
  ["....NNN......", "...NNNNN.....", "...mmmmm.....", "..mmmmmmmmm..", ".mmmmmmmmmmm.", "mmmmmmmmmmmmm", "mNNNNNNNNNNNm", ".mmmmmmmmmmm.", ".mmmmmmmmmm..", "..mm...mmm...", "..mm...mmm...", "..mm.mmmmm...", "..mm.mmmmm...", "...mmmmmmm...", "...mmmmmmm...", "...mmmmmmm..."],
];

// ---- the startrek sprites ------------------------------------------------------------------
// Ships fly nose to the right, side views except the Bird-of-Prey, the Defiant and the cube (from above).
// Officers are generic: the era's uniform colours, no one in particular.
S.enterprise = [
  ["..mmmmmmmmmmmmmmo..............", ".NnnnnnnnnnnnnnnN..............", "........nN.............wwmm....", ".........nN.....mmmmmmmmmmmmm..", "..........nN..nnnnnnnnnnnnnnnnn", "...........nN.....mmmmmmmmmmm..", "........mmmmmmmmmmmmmNn........", ".......mmmmmmmmmmmmmmmmo.......", "........NNNNNNNNNNNNNNN........"],
  ["..mmmmmmmmmmmmmmr..............", ".NnnnnnnnnnnnnnnN..............", "........nN.............wwmm....", ".........nN.....mmmmmmmmmmmmm..", "..........nN..nnnnnnnnnnnnnnnnn", "...........nN.....mmmmmmmmmmm..", "........mmmmmmmmmmmmmNn........", ".......mmmmmmmmmmmmmmmmy.......", "........NNNNNNNNNNNNNNN........"],
];
S.enterprised = [
  ["...................wwmmmmm..........", ".............mmmmmmmmmmmmmmmmmmm....", "...........nnnnnnnnnnnnnnnnnnnnnnnnn.", "......................mmmmmmmmmm.....", "uuuuuuuuuuuuuur.....mmmmmmm..........", "NNNNNNNNNNNNNNN...mmmmmmmmm..........", "......NN.....mmmmmmmmmmmmmo..........", ".......NNmmmmmmmmmmmmmmmm............", ".........nnnnnnnnnnnnn..............."],
  ["...................wwmmmmm..........", ".............mmmmmmmmmmmmmmmmmmm....", "...........nnnnnnnnnnnnnnnnnnnnnnnnn.", "......................mmmmmmmmmm.....", "ccccccccccccccr.....mmmmmmm..........", "NNNNNNNNNNNNNNN...mmmmmmmmm..........", "......NN.....mmmmmmmmmmmmmy..........", ".......NNmmmmmmmmmmmmmmmm............", ".........nnnnnnnnnnnnn..............."],
];
S.birdofprey = [[
  "......Gr...........", ".....GgG...........", ".....GgG...........", "....GggG...........", "...GgggG...........", "..GGgggGG..........",
  "GGggggggG....GGgG..", "GgggggkgggggggggggR", "GGggggggG....GGgG..",
  "..GGgggGG..........", "...GgggG...........", "....GggG...........", ".....GgG...........", ".....GgG...........", "......Gr...........",
]];
S.defiant = [
  ["nnnnnnnnnr......", "NmmmmmmmmmNn....", ".Nmmmmmmmmmmmn..", "uNmmmmmNmmmmmmmn", "uNmmmmmmmmmmmmmw", "uNmmmmmNmmmmmmmn", ".Nmmmmmmmmmmmn..", "NmmmmmmmmmNn....", "nnnnnnnnnr......"],
  ["nnnnnnnnnr......", "NmmmmmmmmmNn....", ".Nmmmmmmmmmmmn..", "cNmmmmmNmmmmmmmn", "cNmmmmmmmmmmmmmw", "cNmmmmmNmmmmmmmn", ".Nmmmmmmmmmmmn..", "NmmmmmmmmmNn....", "nnnnnnnnnr......"],
];
S.borgcube = [
  ["..NNNNNNNNNNN", ".NnNkNnNkNnNN", "NNNNNNNNNNNkN", "NkxkGkxkkxkNN", "NxgxkxxGxkxkN", "NkxkxkgkxkxNN", "NxkGkxkxkgxkN",
   "NkxkxkxkxkxNN", "NxgxkGkxkxGkN", "NkxkxkxgxkxNN", "NxkxGxkxkxkkN", "NkxkxkxkxGxN.", "NNNNNNNNNNN.."],
];
S.borgcube.push(Pixel.swap(S.borgcube[0], { g: "G", G: "g" }));
// Deep Space Nine from the side: the docking ring, the habitat ring, the core, and the pylons curving in.
S.ds9 = [
  [".....dd.......dd.....", "...dd.....n.....dd...", "..d......nnn......d..", "..d......dyd......d..", "..d......dBd......d..",
   "...d.....dBd.....d...", "BdddddddddddddddddddB", ".BbbybbbybbbybbbybbB.", "..BBBBBBBBBBBBBBBBB..", "...d.....dBd.....d...",
   "..d......dyd......d..", "..d......ddd......d..", "..d.......d.......d..", "...dd...........dd...", ".....dd.......dd....."],
];
S.ds9.push(Pixel.swap(S.ds9[0], { y: "w" }));
// The Bird-of-Prey's torpedoes, then the Enterprise's phaser back at it.
const SHOTS = [
  "..Rro...........", "........Rro.....", "yoooooooooooooo.", "................",
].map((s, i) => Array.from({ length: 15 }, (_, y) => (y === (i === 2 ? 10 : 8) ? s : "................")));
S.duelstar = [0, 1, 2, 3].map((i) => Pixel.join([S.birdofprey[0], SHOTS[i], S.enterprise[i % 2]], 1));
// Officers: one figure drawn once, coloured by era, phaser (n) held out to the right, two strides.
// l is the uniform, v the yoke, h the hair.
const OFFICER = [".hhh...", ".sss...", ".sss...", "vvvvv..", "lllllsn", "llll...", ".lll...", ".NNN..."];
const STRIDE = [[".N.N...", ".N.N...", "NN.NN.."], [".N.N...", "N...N..", "N...N.."]];
const REACH = 16;   // how far the lead officer's phaser beam reaches past the team
// An away team's frames: 0 standing, 1 a stride, 2 and 3 the same firing, 4-8 the transporter from solid to sparks,
// 9 gone. Season.away plays them, and Motion off shows frame 0.
const awayTeam = (looks, glow) => {
  const pose = (f, fire) => { const t = Pixel.join(looks.map(([l, v, h]) => Pixel.swap(OFFICER.concat(STRIDE[f]), { l, v, h })), 2);
    const w = Math.max(...t.map((r) => r.length)); return t.map((r, y) => r.padEnd(w, ".") + (fire && y === 4 ? "o".repeat(REACH - 1) + "y" : ".".repeat(REACH))); };
  const rows = pose(0), w = rows[0].length, lit = new Set();
  rows.forEach((r) => [...r].forEach((c, x) => { if (c !== ".") lit.add(x); }));
  const dot = (x, y, k) => ((Math.imul(x + 1, 73856093) ^ Math.imul(y + 1, 19349663) ^ Math.imul(k + 1, 83492791)) >>> 0) % 7;   // scattered, the same every time
  const spark = (k) => rows.map((r, y) => [...r].map((c, x) => (lit.has(x) && dot(x, y, k) < 2 ? (dot(x, y, k + 9) < 3 ? glow : "w") : ".")).join(""));
  const mix = (k) => rows.map((r, y) => [...r].map((c, x) => (c === "." ? (lit.has(x) && (x + y + k) % 5 === 0 ? glow : ".") : (x + y + k) % 2 ? c : "w")).join(""));
  return [rows, pose(1), pose(0, true), pose(1, true), mix(0), mix(1), spark(2), spark(1), spark(0), rows.map(() => ".".repeat(w))];
};
S.awayclassic = awayTeam([["y", "y", "b"], ["u", "u", "k"], ["r", "r", "z"]], "y");
S.awaynext = awayTeam([["r", "N", "n"], ["y", "N", "B"], ["t", "N", "d"]], "c");
S.awaystation = awayTeam([["N", "y", "k"], ["N", "r", "b"], ["N", "t", "z"]], "c");
// What they fire at: a generic alien, arms down then up. (Not `alien`: that name is a scene pack's sprite.)
S.hostile = [
  ["..v.v..", "...v...", ".vvvvv.", "vvkvkvv", ".vvvvv.", "..vvv..", ".vvvvv.", "v.vvv.v", "v.vvv.v", "..v.v..", ".vv.vv."],
  ["..v.v..", "...v...", ".vvvvv.", "vvkvkvv", ".vvvvv.", "v.vvv.v", "vvvvvvv", "..vvv..", "..vvv..", "..v.v..", ".vv.vv."],
];
// Tribbles: one, in four furs; Pixel.pile heaps as many as the hour says.
S.tribble = [[".ddd.", "dbdbd", "ddddd", ".bdb."], [".....", ".ddd.", "dbdbd", "ddddd"]];

// ---- the Battlestar Galactica sprites ------------------------------------------------------
// Side views, nose to the right, except the Raiders and the basestar. People are generic: the fleet's uniforms,
// no one in particular. over lays one drawing over another; padded adds clear rows and columns around one.
const over = (rows, x0, y0, art) => { const g = rows.map((r) => [...r]);
  art.forEach((r, y) => [...r].forEach((c, x) => { if (c !== "." && g[y0 + y] && x0 + x >= 0 && x0 + x < g[y0 + y].length) g[y0 + y][x0 + x] = c; }));
  return g.map((r) => r.join("")); };
const padded = (f, top, right, bottom, left) => { const w = Math.max(...f.map((r) => r.length)) + left + right, blank = ".".repeat(w);
  return [...Array(top).fill(blank), ...f.map((r) => (".".repeat(left) + r).padEnd(w, ".")), ...Array(bottom).fill(blank)]; };
// The battlestar: engines at the back, the tower on top, the flight pod's lit landing bay along the side.
const GALACTICA = [
  "...................nNNn...........................", "..................nmmmmn..........................",
  "...NNNNN.......NNNmmmmmmNNNNNNNNNNNNNNNNNN........", ".NNmmmmmNNNNNNNmmmmmmmmmmmmmmmmmmmmmmmmmmmNNNNN...",
  "oNmmnmmmmmmmmmmmnnmmmmmmmmmmmmmnnmmmmmmmmmmmmmmNN.", "yNmmnmmNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNmmmmmmmmmN",
  "oNmmnmmNkkykkkkkkkkkkkkkkkkkkkkkkkkkykkNNmmmmmmmN.", "yNmmnmmNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNmmmmmmNN..",
  "oNmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmNN....", ".NNmmmmmmmmnnmmmmmmmmmmmmmmnnmmmmmmmmmmmmNNN......",
  "...NNNNN..NNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNN........",
];
// Its flak barrage: bursts above and below, new ones each frame while the old ones fade.
const PUFF = [[".y.", "ywy", ".y."], ["n.n", ".m.", "n.n"]];
const flak = (ship, k) => { let g = padded(ship, 5, 4, 5, 2); const H = g.length, W = g[0].length;
  for (let i = 0; i < 8; i++) { const h = (a) => ((Math.imul(i * 7 + a + 1, 2654435761) ^ Math.imul(k + 3, 40503)) >>> 0) % 997;
    g = over(g, h(0) % (W - 3), i % 2 ? h(2) % 3 : H - 3 - (h(2) % 3), PUFF[(i + k) % 2]); }
  return g; };
S.galactica = [0, 1, 2, 3].map((k) => flak(k % 2 ? Pixel.swap(GALACTICA, { o: "y", y: "o" }) : GALACTICA, k));
// A Viper: three engines, the canopy, a red stripe on the fin.
S.viper = [[".NN..........", ".NrN.........", "oNmmmmmccmm..", "yNmmmmmmmmmmw", "oNNNnmmmmm...", "....N........"]];
S.viper.push(Pixel.swap(S.viper[0], { o: "y", y: "o" }));
// A Cylon Raider from above, wings swept back, its red eye sweeping the slit at the front.
const RAIDER = ["nn..........", ".nNn........", "..nNNn......", "...nNNNnk...", "....NNNNkm..", "...nNNNnk...", "..nNNn......", ".nNn........", "nn.........."];
S.raider = [3, 4, 5, 4].map((y) => over(RAIDER, 8, y, ["r"]));
// A Viper on a Raider's tail, tracers between them.
const TRACERS = ["y..y..y..y..", ".y..y..y..y.", "..y..y..y..y"].map((t) => Array.from({ length: 9 }, (_, y) => (y === 6 ? t : "............")));
S.dogfight = [0, 1, 2, 3, 4, 5].map((i) => Pixel.join([S.viper[i % 2], TRACERS[i % 3], S.raider[i % 4]], 1));
// A Raptor: boxy, a long window, landing gear down. (Not `raptor`: that name is a scene pack's dinosaur.)
S.ftlraptor = [["..NNNNNNNN...", ".NmmmmmmmmNN.", "oNmmmmmcccmmN", "yNmmmmmmmmmmN", ".NNNNNNNNNNN.", "..n......n..."]];
S.ftlraptor.push(Pixel.swap(S.ftlraptor[0], { o: "y", y: "o" }));
// The ragtag fleet: a freighter and a liner, slow and high.
const FREIGHTER = ["..bbb.bbb.bbb...", "NNbbbNbbbNbbbNNm", "oNNNNNNNNNNNNNNN", "..NNNNNNNNNNNN.."];
const LINER = ["....nnnnn.......", "..nmmmmmmmmmn...", "ommwmwmwmwmwmmmn", "ommmmmmmmmmmmmmN", "..NNNNNNNNNNNN.."];
S.fleet = [Pixel.join([FREIGHTER, LINER], 6)];
S.fleet.push(Pixel.swap(S.fleet[0], { o: "y" }));
// A basestar: two three-armed stars, one light and one dark, the core pulsing red.
S.basestar = [[
  "........n........", ".......nmn.......", "..N....nmn....N..", "..NN...nmn...NN..", "...NNN.nmn.NNN...",
  "....NNNnmnNNN....", ".....NNmmmNN.....", "......mmrmm......", ".....NNmmmNN.....", "....mmmNnNmmm....",
  "...mmm.NnN.mmm...", "..mm...NnN...mm..", "..m....NnN....m..", ".......NnN.......", "........N........",
]];
S.basestar.push(Pixel.swap(S.basestar[0], { r: "R", n: "N" }));
// A Centurion: chrome, the red eye sweeping its visor, two strides. Frames 0-7 walk the eye across and back.
// Fourteen rows with its legs: the street leaves 28 px (32 high less its 2 px border and the 2 px the walkers stand up) at scale 2 (a test checks every scene).
const CENTURION = ["..mmmmm..", ".mmmmmmm.", ".mkkkkkm.", "..mmmmm..", "...nmn...", ".mmmmmmm.", "mmnmmmnmm",
  "mmmnnnmmm", "m.mmmmm.m", "n.mmmmm.n"];
const MARCH = [["..mm.mm..", "..mm.mm..", "..nn.nn..", ".mmm.mmm."], [".mm...mm.", ".mm...mm.", ".nn...nn.", "mmm...mmm"]];
const EYE = [2, 3, 4, 5, 6, 5, 4, 3];
const centurion = (k, leg, fire) => over(over(CENTURION.concat(MARCH[leg]), EYE[k % 8], 2, ["r"]), 0, 8, [fire ? "w" : "m"]);
S.centurions = [0, 1, 2, 3, 4, 5, 6, 7].map((k) => Pixel.join([centurion(k, k % 2), centurion(k + 2, k % 2), centurion(k + 4, k % 2)], 3));
// Colonial Marines (helmet, fatigues, rifle out) hold a corridor against a Centurion: tracers out, red fire back.
const MARINE = [".NNN....", "NNNNN...", ".sss....", ".sss....", "iiiii...", "iiiiinnn", "iiii....", ".iii....", ".i.i....", ".i.i....", ".i.i....", "NN.NN..."];
const marine = (skin, fire) => Pixel.swap(MARINE, { s: skin }).map((r, y) => r + (fire && y === 5 ? "y" : "."));
const VOLLEY = ["yy....................", "........yy..yy........", "..................rr..", "........rr............"]
  .map((v) => Array.from({ length: 14 }, (_, y) => (y === 8 ? v : ".".repeat(v.length))));
S.firefight = VOLLEY.map((v, i) => Pixel.join([marine("s", i < 2), marine("d", i === 1), v, centurion(i * 2, 0, i === 2)], 1));
// Pilots in flight suits, helmets under their arms, off to the hangar deck.
const PILOT = [".hhh...", ".sss...", ".sss...", "ooooo..", "oooooww", "oooo.mw", ".ooo...", ".ooo..."];
const LEGS = [[".o.o...", ".o.o...", "NN.NN.."], [".o.o...", "o...o..", "N...N.."]];
S.pilots = [0, 1].map((f) => Pixel.join([["b", "s"], ["k", "d"]].map(([h, s]) => Pixel.swap(PILOT.concat(LEGS[f]), { h, s })), 2));

// ---- the seasons --------------------------------------------------------------------------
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
// Franchise scenes, the owner's exceptions (CLAUDE.md): drawn like the seasons and shown on their own day by the
// calendar (theme.js), but listed and shuffled with the scene packs, so each has a champion and a shot colour.
const FRANCHISES = {
  // Star Wars: TIEs chase an X-wing and the Falcon across the masthead, the Death Star hangs over the name,
  // a stormtrooper and a droid patrol the street, and Luke and Vader duel in front of the office.
  // The stars are the theme's (starwars.css).
  starwars: { label: "Star Wars", champ: "xwing", shot: "r",
    sky: [{ s: "chase", scale: 1, dur: 24, y: 12 }, { s: "escape", scale: 1, dur: 32, y: 2 }],
    deco: [{ s: "deathstar", scale: 3, at: "right" }],
    street: [{ s: "duel", scale: 2, still: 0.62 }, { s: "stormtrooper", scale: 2, dur: 30 }, { s: "droid", scale: 2, dur: 38 }],
  },
  // Star Trek: the original Enterprise trades torpedoes and phasers with a Bird-of-Prey, another Bird-of-Prey
  // decloaks and cloaks again, the Next Generation Enterprise goes to warp, the Defiant passes and a Borg cube drifts.
  // Deep Space Nine hangs over the name. Away teams from three eras beam in somewhere new each time, advance
  // firing at an alien, and beam out (Season.away); and the
  // tribbles multiply: one at midnight, twelve by ten at night. The stars and the panels are the theme's (startrek.css).
  startrek: { label: "Star Trek", champ: "enterprise", shot: "o",
    sky: [{ s: "duelstar", scale: 1, dur: 30, y: 2, ft: 0.22 }, { s: "enterprised", scale: 1, dur: 20, y: 44, warp: true },
      { s: "birdofprey", scale: 1, dur: 26, y: 18, cloak: true }, { s: "defiant", scale: 1, dur: 46, y: 58 }, { s: "borgcube", scale: 1, dur: 95, y: 8, ft: 0.6 }],
    deco: [{ s: "ds9", scale: 3, at: "right" }],
    street: [{ s: "awayclassic", scale: 2, still: 0.1, away: "hostile" }, { s: "awaynext", scale: 2, still: 0.42, away: "hostile" },
      { s: "awaystation", scale: 2, still: 0.7, away: "hostile" }, { s: "tribble", scale: 2, still: 0.9, ft: 0.4,
        pile: [{}, { d: "z", b: "d" }, { d: "b", b: "B" }, { d: "e", b: "z" }] }],
  },
  // Battlestar Galactica: the battlestar jumps in, crosses under a flak barrage and jumps away (FTL); a Viper chases
  // a Raider, Raiders swarm, a Raptor jumps, and the ragtag fleet crawls along the top. A basestar hangs over the
  // name. On the street Centurions march with their eyes sweeping, pilots head for the hangar deck, and Marines
  // hold a corridor against a Centurion. The stars and DRADIS are the theme's (galactica.css).
  galactica: { label: "Battlestar Galactica", champ: "viper", shot: "y",
    sky: [{ s: "galactica", scale: 1, dur: 60, y: 6, ft: 0.3, ftl: true }, { s: "dogfight", scale: 1, dur: 16, y: 44, ft: 0.12 },
      { s: "raider", scale: 1, dur: 13, y: 22, n: 3, wobble: true, ft: 0.15 }, { s: "viper", scale: 1, dur: 10, y: 60, n: 2 },
      { s: "ftlraptor", scale: 1, dur: 24, y: 72, ftl: true }, { s: "fleet", scale: 1, dur: 120, y: 0 }],
    deco: [{ s: "basestar", scale: 3, at: "right" }],
    street: [{ s: "centurions", scale: 2, dur: 36, ft: 0.16 }, { s: "firefight", scale: 2, still: 0.55, ft: 0.22 },
      { s: "pilots", scale: 2, dur: 44 }],
  },
};
// Scene packs (packs.js, loaded first) and the franchises: picked in Admin, or shuffled. The packs' sprites join S.
const PACKS = Object.assign({}, (window.NIGHTDESK_PACKS && window.NIGHTDESK_PACKS.scenes) || {}, FRANCHISES);
Object.assign(S, (window.NIGHTDESK_PACKS && window.NIGHTDESK_PACKS.sprites) || {});
window.NIGHTDESK_SCENES = PACKS;
const sceneOf = (id) => SEASONS[id] || PACKS[id];
window.Pixel = Pixel;   // floor.js draws its people with it

const Season = {
  timer: null, shown: "", hold: null, fighting: false, heap: null,
  heapSize: () => Math.min(12, 1 + Math.floor(new Date().getHours() / 2)),   // a heap: one at midnight, twelve by ten at night
  // Shuffle: one pack per slot of `shuffle_every` minutes, chosen from the time alone, so every tab and
  // device shows the same one, and never the same pack twice in a row.
  every() { const m = parseInt(localStorage.getItem("nightdesk.shuffle_every") || "60", 10); return [15, 60, 240, 1440].includes(m) ? m : 60; },
  slot(now) { const ms = Season.every() * 60000, off = new Date(now).getTimezoneOffset() * 60000; return Math.floor((now - off) / ms); },
  // A fixed shuffled order of every pack, walked one slot at a time: each pack in turn, never twice in a row.
  pickFor(slot) {
    const ids = Object.keys(PACKS); if (!ids.length) return "";
    let seed = 20261214; const rnd = () => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return seed / 4294967296; };
    for (let i = ids.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [ids[i], ids[j]] = [ids[j], ids[i]]; }
    return ids[((slot % ids.length) + ids.length) % ids.length];
  },
  // The end of the slot `now` is in: the next shuffle change.
  slotEnd(now) { const ms = Season.every() * 60000, off = new Date(now).getTimezoneOffset() * 60000; return (Season.slot(now) + 1) * ms + off; },
  // A scene the owner picked while shuffling (`shuffle_hold`, saved for every device): "<until, epoch s>-<id>".
  // It shows until the next change, then shuffling carries on. An end time, not a slot, so time zones agree.
  held(now) {
    const m = /^(\d{1,12})-([a-z0-9][a-z0-9-]*)$/.exec(localStorage.getItem("nightdesk.shuffle_hold") || "");
    return m && (now || Date.now()) < Number(m[1]) * 1000 && sceneOf(m[2]) ? m[2] : "";
  },
  holdFor(id, now) { return Math.ceil(Season.slotEnd(now || Date.now()) / 1000) + "-" + id; },
  resolve(now) {
    const id = document.documentElement.dataset.season; if (id !== "shuffle") return id;
    const t = now || Date.now(), slot = Season.slot(t);
    return Season.hold && Season.hold.slot === slot ? Season.hold.id : Season.held(t) || Season.pickFor(slot);
  },
  // The owner picked a scene while shuffling: it takes the sky now (a takeover, unless Motion is off).
  take(id) {
    if (Season.fighting || id === Season.shown) return Season.draw();
    Season.hold = null;
    if (Season.shown && document.documentElement.dataset.motion !== "off") Season.battle(Season.shown, id, true); else Season.draw(id);
  },
  // Called every 20 s: when the slot turns over, the incoming pack fights the sky away from the old one.
  tick() {
    if (Season.fighting || document.hidden) return;
    const next = Season.resolve();
    if (next === Season.shown) { if (Season.heap !== null && Season.heap !== Season.heapSize()) Season.draw(); return; }
    if (document.documentElement.dataset.season === "shuffle" && Season.shown && document.documentElement.dataset.motion !== "off") Season.battle(Season.shown, next);
    else Season.draw();
  },
  // Admin's preview: a takeover now, by a pack other than the one showing; it holds until the slot turns.
  preview() {
    if (Season.fighting) return;
    const ids = Object.keys(PACKS).filter((k) => k !== Season.shown); const to = ids[Math.floor(Math.random() * ids.length)];
    Season.hold = { id: to, slot: Season.slot(Date.now()) };
    if (Season.shown && document.documentElement.dataset.motion !== "off") Season.battle(Season.shown, to, true); else Season.draw(to);
  },
  champOf(def) {
    if (def.champ) return def.champ;
    const first = (def.sky || [])[0] || (def.street || [])[0] || (def.deco || [])[0] || def.fall || def.rise;
    return first ? first.s : "confetti";
  },
  // The handover: three of the old pack's champions hold the left of the sky, three of the new one's fly in
  // from the right, fire is exchanged, the old ones are hit and burst, the winners hop, and the new scene
  // is drawn. About seven seconds; never with motion off. Only the sky: the building is not touched.
  battle(fromId, toId, force) {
    const from = sceneOf(fromId), to = sceneOf(toId), sky = document.querySelector(".masthead");
    if (!from || !to || !sky) { Season.draw(); return; }
    Season.fighting = true;
    const lively = document.documentElement.dataset.motion === "lively", R = Math.random;
    const layer = document.createElement("div"); layer.className = "season battle"; layer.setAttribute("aria-hidden", "true");
    sky.querySelectorAll(".season:not(.battle)").forEach((n) => n.classList.add("losing"));
    sky.prepend(layer);
    const W = sky.clientWidth, H = sky.clientHeight, big = innerWidth > 820 ? 1 : 0;
    const make = (def, side, i) => {
      const sh = Pixel.sheet(S[Season.champOf(def)] || S.confetti); const e = Pixel.el(sh, 2 + big, "fighter " + side);
      const w = sh.w * (2 + big), h = sh.h * (2 + big), y = Math.max(2, Math.min(H - h - 2, H * (0.12 + i * 0.28) + (R() - 0.5) * 8));
      const x = side === "old" ? W * (0.05 + i * 0.09) : W * (0.62 + i * 0.1);
      e.style.top = y + "px"; e.style.left = x + "px"; layer.appendChild(e);
      return { e, x, y, w, h, alive: true };
    };
    const olds = [0, 1, 2].map((i) => make(from, "old", i)), news = [0, 1, 2].map((i) => make(to, "new", i));
    news.forEach((n, i) => n.e.animate([{ transform: "scaleX(-1) translateX(" + (-(W - n.x + 40)) + "px)" }, { transform: "scaleX(-1)" }],
      { duration: 900 + i * 150, easing: "cubic-bezier(.2,.8,.3,1)" }));
    const banner = document.createElement("div"); banner.className = "battlecall"; banner.textContent = to.label + " attacks";
    layer.appendChild(banner);
    const colour = (def) => Pixel.PAL[def.shot] || Pixel.PAL.y;
    const fire = (a, b, col, miss) => {
      if (!a.alive) return;
      const bolt = document.createElement("i"); bolt.className = "bolt"; bolt.style.background = col; bolt.style.boxShadow = "0 0 6px " + col;
      layer.appendChild(bolt);
      const x0 = a.x + (a === b ? 0 : a.w / 2), y0 = a.y + a.h / 2, x1 = b.x + b.w / 2, y1 = b.y + b.h / 2 + (miss ? (R() < 0.5 ? -1 : 1) * (b.h + 8) : 0);
      bolt.animate([{ left: x0 + "px", top: y0 + "px" }, { left: x1 + "px", top: y1 + "px" }], { duration: 320, easing: "linear" }).onfinish = () => bolt.remove();
    };
    const burst = (t) => {
      t.alive = false; t.e.classList.add("hit");
      setTimeout(() => {
        const f = document.createElement("div"); f.className = "fw"; f.style.left = (t.x + t.w / 2) + "px"; f.style.top = (t.y + t.h / 2) + "px";
        [colour(from), Pixel.PAL.w, Pixel.PAL.o].forEach((c, k) => { for (let i = 0; i < 6; i++) { const a = ((i + k / 3) / 6) * Math.PI * 2, d = 10 + R() * 16, sp = document.createElement("i");
          sp.style.cssText = "--dx:" + (Math.cos(a) * d).toFixed(0) + "px;--dy:" + (Math.sin(a) * d).toFixed(0) + "px;background:" + c; f.appendChild(sp); } });
        layer.appendChild(f); t.e.remove(); setTimeout(() => f.remove(), 1400);
      }, 380);
    };
    const pick = (list) => { const l = list.filter((x) => x.alive); return l[Math.floor(R() * l.length)]; };
    const timers = [];
    const every = (ms, fn) => timers.push(setInterval(fn, ms));
    setTimeout(() => {
      every(lively ? 120 : 200, () => { const a = pick(news), b = pick(olds); if (a && b) fire(a, b, colour(to), R() < 0.35); });
      every(lively ? 260 : 420, () => { const a = pick(olds), b = pick(news); if (a && b) fire(a, b, colour(from), true); });
    }, 1000);
    [2300, 3300, 4300].forEach((ms, i) => setTimeout(() => burst(olds[i]), ms));
    setTimeout(() => { timers.forEach(clearInterval); banner.textContent = to.label + " takes the sky";
      news.forEach((n, i) => setTimeout(() => n.e.classList.add("win"), i * 120)); }, 4900);
    setTimeout(() => { Season.fighting = false; Season.draw(force ? toId : undefined); }, 6800);
  },
  draw(forceId) {
    const root = document.documentElement, id = forceId || Season.resolve(), def = sceneOf(id);
    Season.shown = def ? id : ""; Season.heap = null;
    if (window.NIGHTDESK_ON_SCENE) window.NIGHTDESK_ON_SCENE(Season.shown);   // app.js names it (the scene tag)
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
        const e = Pixel.el(sheet(a.s, a.re), a.scale + big, "fly" + (a.wobble ? " wobble" : "") + (a.float ? " floaty" : "") + (a.warp ? " warp" : "")
          + (a.cloak ? " cloak" : "") + (a.ftl ? " ftl" : ""), a.ft || (a.s === "team" ? 0.22 : 0.18));
        e.style.setProperty("--y", (a.y + i * 14 + R() * 10).toFixed(0) + "%"); e.style.setProperty("--d", (a.dur * (0.85 + R() * 0.3)).toFixed(1) + "s");
        e.style.setProperty("--delay", "-" + (R() * a.dur).toFixed(1) + "s"); box.appendChild(e); } });
      const drift = def.fall || def.rise;
      if (drift) { const n = Math.round(drift.n * (lively ? 1.8 : 1));
        const multi = drift.multi === true ? ["y", "p", "c", "g", "v", "o"].map((c) => ({ y: c })) : drift.multi;
        for (let i = 0; i < n; i++) {
          const re = multi ? multi[i % multi.length] : null;
          const e = Pixel.el(sheet(drift.s, re), drift.scale, def.rise ? "rise" : "fall");
          e.style.cssText += ";--x:" + (R() * 100).toFixed(1) + "%;--d:" + (7 + R() * 9).toFixed(1) + "s;--delay:-" + (R() * 16).toFixed(1)
            + "s;--drift:" + ((R() - 0.5) * (drift.straight ? 8 : 60)).toFixed(0) + "px;--spin:" + (drift.straight ? 0 : (R() - 0.5) * 540).toFixed(0) + "deg;--o:" + (0.55 + R() * 0.4).toFixed(2);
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
      def.street.forEach((a) => {
        let k = a.s;   // a heap grows through the day (Season.heapSize); tick redraws it when it does
        if (a.pile) { const n = Season.heap = Season.heapSize(); k = a.s + "x" + n; S[k] = S[k] || Pixel.pile(S[a.s], n, a.pile); }
        const e = Pixel.el(sheet(k, a.re), a.scale, a.still !== undefined ? "stand" : "walk" + (a.hop ? " hop" : "") + (a.side ? " side" : ""), a.ft || (a.hop ? 0.3 : 0.25));
        if (a.still !== undefined) e.style.left = (a.still * 100).toFixed(0) + "%";
        else { e.style.setProperty("--d", a.dur + "s"); e.style.setProperty("--delay", "-" + (R() * a.dur).toFixed(1) + "s"); }
        if (still && a.still === undefined) e.style.left = (20 + R() * 60).toFixed(0) + "%";
        w.appendChild(e);
        if (a.away && !still) Season.away(e, sheet(k, a.re), sheet(a.away, [{}, { v: "g" }, { v: "o" }][Math.floor(R() * 3)]), a.scale, w); });
      street.appendChild(w); }
  },
};
// An away team (frames from awayTeam): beam in at a new spot, advance with phasers out while the lead fires at an
// alien that appears ahead, the alien blinks out, the team beams out, and after a pause it all starts somewhere else.
// Positions change, so timers drive it; it stops when the scene is redrawn (the element leaves the page).
Season.away = async function (e, sh, foeSheet, scale, box) {
  const R = Math.random, wait = (ms) => new Promise((r) => setTimeout(r, ms)), W = sh.w * scale, fw = foeSheet.w * scale;
  const show = (i) => { e.style.backgroundPosition = (-i * W) + "px 0"; };
  e.classList.remove("frames"); show(9);
  await wait(R() * 5000);
  while (e.isConnected) {
    const span = box.clientWidth, walk = 30 + R() * 40, x = 6 + R() * Math.max(10, span - W - walk - 12);
    e.style.left = x.toFixed(0) + "px";
    for (const i of [8, 7, 6, 5, 4]) { show(i); await wait(140); }
    show(0); await wait(500);
    const foe = Pixel.el(foeSheet, scale, "stand"); foe.style.left = Math.min(span - fw, x + W + walk - REACH * scale / 3).toFixed(0) + "px";
    box.appendChild(foe); foe.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400 });
    for (let s = 0; s < 16 && e.isConnected; s++) {   // a stride every 200 ms, firing on every other pair
      show((s % 4 > 1 ? 2 : 0) + (s % 2)); e.style.left = (x + (walk * (s + 1)) / 16).toFixed(0) + "px"; await wait(200);
    }
    foe.animate([{ opacity: 1 }, { opacity: 0 }, { opacity: 1 }, { opacity: 0 }, { opacity: 1 }, { opacity: 0 }], { duration: 600, fill: "forwards" }).onfinish = () => foe.remove();
    show(0); await wait(900);
    for (const i of [4, 5, 6, 7, 8]) { show(i); await wait(140); }
    show(9); await wait(2500 + R() * 5000);
  }
};
window.Season = Season;
Season.draw();
setInterval(Season.tick, 20000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !Season.fighting && Season.resolve() !== Season.shown) Season.draw(); });
