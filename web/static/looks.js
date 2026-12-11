// Looks: the 8-bit animation in each window of the Night Office. Every project gets one at
// random the first time it is seen; the pencil on a window changes it. Drawn here, pixel by
// pixel, as rows of palette letters (see season.js, Pixel.PAL); nothing is copied art.
// The ids must match LOOKS in nightdesk/looks.py (a test checks).
"use strict";
window.NIGHTDESK_LOOKS = {
  typist: { label: "Typist", t: 0.25, frames: [
    ["....xxx.....", "...xxxxx....", "...xxxxx....", "....xxx.....", "..xxxxxxx.kk", ".xxxxxxxxxkk", ".xxxxxxxx.kk", "xxxxxxxxxxxx", "x..........x"],
    [".....xxx....", "....xxxxx...", "....xxxxx...", ".....xxx....", "..xxxxxxx.kk", ".xxxxxxx.xkk", ".xxxxxxxx.kk", "xxxxxxxxxxxx", "x..........x"]] },
  robot: { label: "Robot", t: 0.3, frames: [
    ["....r.....", "....n.....", "..nnnnn...", "..ncncn...", "..nnnnn...", "...nnn....", ".nnnnnnn..", "nn.nnn.nn.", "kkkkkkkkkk"],
    ["....N.....", "....n.....", "..nnnnn...", "..nnnnn...", "..nnnnn...", "...nnn....", ".nnnnnnn..", "n..nnn..n.", "kkkkkkkkkk"]] },
  cat: { label: "Cat on the keys", t: 0.3, frames: [
    ["x...x.......", "xx.xx.......", "xyxyx......x", "xxxxx.....x.", ".xxxxxxxxx..", ".xxxxxxxxx..", ".x.x...x.x..", "mmmmmmmmmmmm", "m.m.m.m.m.m."],
    ["x...x.......", "xx.xx......x", "xyxyx.....x.", "xxxxx....x..", ".xxxxxxxxx..", ".xxxxxxxxx..", "..x.x...x.x.", "mmmmmmmmmmmm", ".m.m.m.m.m.m"]] },
  wizard: { label: "Wizard", t: 0.28, frames: [
    ["....v.......", "...vvv......", "..vvyvv.....", ".vvvvvvv....", "...sss...y..", "...wsw..n...", "..vvvvv.n...", ".vvvvvvvn...", ".vvvvvvv....", "..v...v....."],
    ["....v.....y.", "...vvv......", "..vvyvv...y.", ".vvvvvvv.y..", "...sss..n...", "...wsw..n...", "..vvvvvvn...", ".vvvvvvv....", ".vvvvvvv....", "..v...v....."]] },
  chef: { label: "Chef", t: 0.3, frames: [
    ["........m...", "..www...m...", ".wwwww......", "..sss.......", "..sks...n...", ".wwwww.n....", "wwwwwwn.....", ".wwwww.NNNN.", "..w.w..NNNN."],
    [".......m....", "..www....m..", ".wwwww......", "..sss.......", "..sks....n..", ".wwwww...n..", "wwwwwww.n...", ".wwwww.NNNN.", "..w.w..NNNN."]] },
  astronaut: { label: "Astronaut", t: 0.5, frames: [
    ["...wwww....", "..wwccww...", "..wcccww...", "..wwwwww...", ".wwwwwwwww.", "w.wwrwww.w.", "..wwwwww...", "..ww..ww...", "..........."],
    ["...........", "...wwww....", "..wwccww...", "..wcccww...", "..wwwwww...", ".wwwwwwwww.", "w.wwrwww.w.", "..wwwwww...", "..ww..ww..."]] },
  hamster: { label: "Hamster wheel", t: 0.16, frames: [
    ["..nnnnnn..", ".n......n.", "n..oo....n", "n.oooo...n", "n.okooo..n", "n..oooo..n", ".n.o..o.n.", "..nnnnnn..", "....nn....", "...nnnn..."],
    ["..nnnnnn..", ".n......n.", "n..oo....n", "n.oooo...n", "n.okooo..n", "n..oooo..n", ".n..oo..n.", "..nnnnnn..", "....nn....", "...nnnn..."]] },
  coffee: { label: "Coffee", t: 0.45, frames: [
    ["...m..m...", "....m..m..", "...m..m...", "..wwwwww..", "..wbbbbww.", "..wbbbbw.w", "..wbbbbww.", "..wwwwww..", ".kkkkkkkk."],
    ["....m..m..", "...m..m...", "....m..m..", "..wwwwww..", "..wbbbbww.", "..wbbbbw.w", "..wbbbbww.", "..wwwwww..", ".kkkkkkkk."]] },
  rocket: { label: "Rocket", t: 0.12, frames: [
    ["....w....", "...www...", "...wcw...", "...www...", "..rwwwr..", "..r.w.r..", "...ooo...", "....y....", "........."],
    ["....w....", "...www...", "...wcw...", "...www...", "..rwwwr..", "..r.w.r..", "...yoy...", "...ooo...", "....y...."]] },
  printer: { label: "Printer", t: 0.4, frames: [
    ["...wwww...", "...wwww...", ".nnnnnnnn.", ".nNNNNNNn.", ".nnnnnngn.", ".nnnnnnnn.", "..wwwwww..", "..wkkkkw..", ".........."],
    ["..........", "...wwww...", ".nnnnnnnn.", ".nNNNNNNn.", ".nnnnnngn.", ".nnnnnnnn.", "..wwwwww..", "..wkkkkw..", "..wwwwww.."]] },
  dj: { label: "DJ", t: 0.22, frames: [
    ["..xxxxx...", ".xsssssx..", ".usksksu..", ".usssssu..", "..sssss...", "..ppppp...", ".ppppppp..", "NNNNNNNNNN", "NcN.NN.NcN"],
    ["..........", "..xxxxx...", ".xsssssx..", ".usksksu..", ".usssssu..", "..ppppp...", ".ppppppp..", "NNNNNNNNNN", "NpN.NN.NpN"]] },
  painter: { label: "Painter", t: 0.6, frames: [
    [".bbbbbbb...", ".bwwwwwb...", ".bwwwwwb.s.", ".bwwwwwb.ss", ".bbbbbbb.pp", "..b...b..pp", ".b.....b.p."],
    [".bbbbbbb...", ".bwrwwwb...", ".bwwwwwb.s.", ".bwwwwwb.ss", ".bbbbbbb.pp", "..b...b..pp", ".b.....b.p."],
    [".bbbbbbb...", ".bwrwuwb...", ".bwwgwwb.s.", ".bwywwwb.ss", ".bbbbbbb.pp", "..b...b..pp", ".b.....b.p."]] },
  octopus: { label: "Octopus", t: 0.2, frames: [
    ["...ppppp...", "..ppppppp..", "..pkpppkp..", "..ppppppp..", "...ppppp...", "..p.p.p.p..", ".p..p.p..p.", "mmmmmmmmmmm"],
    ["...ppppp...", "..ppppppp..", "..pkpppkp..", "..ppppppp..", "...ppppp...", "...p.p.p.p.", "..p.p..p.p.", "mmmmmmmmmmm"]] },
  dog: { label: "Dog", t: 0.22, frames: [
    ["......bb..", ".....bkbb.", "b....bbbbx", ".bbbbbbb..", ".bbbbbbb..", ".b.b..b.b."],
    ["......bb..", "b....bkbb.", ".b...bbbbx", ".bbbbbbb..", ".bbbbbbb..", ".b.b..b.b."]] },
  ufo: { label: "UFO", t: 0.3, frames: [
    ["...ccc....", "..ccccc...", ".nnnnnnn..", "nnynnynnn.", ".nnnnnnn..", "...yyy....", "..y.y.y...", ".y.....y..", "....g....."],
    ["...ccc....", "..ccccc...", ".nnnnnnn..", "nynnynnyn.", ".nnnnnnn..", "...yyy....", "..y.g.y...", ".y.....y..", ".........."]] },
  smith: { label: "Blacksmith", t: 0.3, frames: [
    ["..ss......", "..ss..n...", ".bbbb.n...", "bbbbbnnn..", ".bbbb.....", ".b..b.NNN.", ".....NNNNN", "......NNN."],
    ["..ss......", "..ss......", ".bbbb.....", "bbbbbnnn.y", ".bbbb.n.y.", ".b..b.NNNy", ".....NNNNN", "......NNN."]] },
  flask: { label: "Lab flask", t: 0.35, frames: [
    ["...w..w...", "....ww....", "....ww....", "...wggw...", "..wggggw..", ".wggggggw.", ".wggggggw.", "..wwwwww.."],
    ["..w..w....", "....ww....", "....ww....", "...wggw...", "..wgggyw..", ".wggggggw.", ".wgygggggw", "..wwwwww.."]] },
  knight: { label: "Knight", t: 0.35, frames: [
    ["..nnn.......", ".nnnnn......", ".nkkkn......", ".nnnnn..w...", "..nnn...w...", ".nnnnnnnn...", ".nnnnn..y...", "..n.n......."],
    ["..nnn.......", ".nnnnn......", ".nkkkn......", ".nnnnn......", "..nnn.......", ".nnnnnnwwww.", ".nnnnn.y....", "..n.n......."]] },
  plant: { label: "Sprout", t: 0.7, frames: [
    ["..........", "..........", "..........", "....g.....", "....g.....", "..bbbbbb..", "..bbbbbb..", "...bbbb..."],
    ["..........", "....g.....", "...gg.....", "....gg....", "....g.....", "..bbbbbb..", "..bbbbbb..", "...bbbb..."],
    ["...ryr....", "....y.....", "...gg.....", "....gg....", "....g.....", "..bbbbbb..", "..bbbbbb..", "...bbbb..."]] },
  fish: { label: "Goldfish", t: 0.45, frames: [
    ["..cccccc..", ".c......c.", "c..oo....c", "c.ooko.o.c", "c..oooo..c", ".c......c.", "..cccccc.."],
    ["..cccccc..", ".c......c.", "c....oo..c", "c.o.okoo.c", "c...oooo.c", ".c......c.", "..cccccc.."]] },
  bird: { label: "Bird", t: 0.3, frames: [
    ["...uu.....", "..uuku....", "..uuuuo...", ".uuuuu....", "uuuuuu....", "..o.o.....", "kkkkkkkkkk"],
    ["..........", "..uu......", ".uuuu.....", "uuuuuku...", "uuuuuuo...", "..o.o.....", "kkkkkkkkkk"]] },
  train: { label: "Train", t: 0.25, frames: [
    ["..m.......", ".m........", "..nn......", "..nn.rrrrr", "nnnnnrwwwr", "nnnnnrrrrr", "nnnnnnnnnn", ".N.N...N.N"],
    ["...m......", "..m.......", "..nn......", "..nn.rrrrr", "nnnnnrwwwr", "nnnnnrrrrr", "nnnnnnnnnn", "N.N...N.N."]] },
  guitar: { label: "Guitarist", t: 0.3, frames: [
    ["...xx.....", "..xssx....", "...ss.....", "..rrrr....", ".rrrrbbbb.", ".rrrbbbB..", "..rr.b....", "..r..r...."],
    ["...xx...y.", "..xssx.yy.", "...ss.....", "..rrrr....", ".rrrbbbbb.", ".rrrrbbB..", "..rr.b....", "..r..r...."]] },
  bee: { label: "Bee", t: 0.25, frames: [
    ["......yk..", ".....ykyw.", "......yk..", "..........", "..p.p.....", "...y......", "..p.p.....", "...g......", "...g......"],
    ["....yk....", "...ykyw...", "....yk....", "..........", "..p.p.....", "...y......", "..p.p.....", "...g......", "...g......"]] },
  crane: { label: "Crane", t: 0.6, frames: [
    ["nnnnnnnnnn", "n.......n.", "n.......y.", "n......yyy", "n.........", "n.........", "nn........", "nnn......."],
    ["nnnnnnnnnn", "n.......n.", "n.......n.", "n.......n.", "n.......y.", "n......yyy", "nn........", "nnn......."]] },
  drummer: { label: "Drummer", t: 0.18, frames: [
    ["...ss.....", "..ssss....", ".n.rr.n...", "...rr.....", ".wwwwwww..", ".wNNNNNw..", ".wwwwwww.."],
    ["...ss.....", "..ssss....", "...rr.....", ".n.rr.n...", ".wwwwwww..", ".wNNNNNw..", ".wwwwwww.."]] },
  frog: { label: "Frog", t: 0.35, frames: [
    ["..........", "..........", "..gg.gg...", ".gkggkgg..", "gggggggg..", ".gg..gg...", "cccccccccc"],
    ["..gg.gg...", ".gkggkgg..", "gggggggg..", ".g......g.", "..........", "..........", "cccccccccc"]] },
  owl: { label: "Night owl", t: 0.5, frames: [
    [".b....b...", ".bbbbbb...", "bywbbywb..", "bykbbykb..", ".bbOObb...", ".bbeebb...", "..bbbb....", "..o..o....", "bbbbbbbbbb"],
    [".b....b...", ".bbbbbb...", "bbbbbbbb..", "bkkbbkkb..", ".bbOObb...", ".bbeebb...", "..bbbb....", "..o..o....", "bbbbbbbbbb"]] },
};
