// Scene packs: 8-bit scenes to pick instead of the calendar's season, or to shuffle through.
// Every sprite here is drawn for Nightdesk, pixel by pixel, as rows of palette letters (season.js,
// Pixel.PAL); none is copied or traced from anything. A pack is a scene in the same shape as a season
// (sky, fall or rise, deco, street) plus `champ`, the sprite that fights for it when shuffling hands
// the sky to another pack, and `shot`, the colour of its fire. Sprites face right.
"use strict";
(function () {
  // A walker, two frames: h hair, s skin, t top, p trousers, k shoes. Optional hat rows go on top.
  const person = (h, s, t, p, k, hat) => {
    const map = (rows) => rows.map((r) => [...r].map((c) => ({ h, s, t, p, k })[c] || c).join(""));
    const body = [".hh...", "hssh..", ".ss...", "tttt..", "tttts.", "stt...", ".tt..."];
    return [(hat || []).concat(map(body.concat([".pp...", "p..p..", "k..k.."]))), (hat || []).concat(map(body.concat([".pp...", ".pp...", ".kk..."])))];
  };
  const text = (word, c) => {   // 3x5 pixel letters, for signs
    const F = { O: ["xxx", "x.x", "x.x", "x.x", "xxx"], P: ["xxx", "x.x", "xxx", "x..", "x.."], E: ["xxx", "x..", "xx.", "x..", "xxx"],
      N: ["x..x", "xx.x", "x.xx", "x..x", "x..x"], H: ["x.x", "x.x", "xxx", "x.x", "x.x"], A: [".x.", "x.x", "xxx", "x.x", "x.x"],
      U: ["x.x", "x.x", "x.x", "x.x", "xxx"], "1": [".x.", "xx.", ".x.", ".x.", "xxx"], L: ["x..", "x..", "x..", "x..", "xxx"],
      V: ["x.x", "x.x", "x.x", "x.x", ".x."], I: ["xxx", ".x.", ".x.", ".x.", "xxx"], W: ["x...x", "x...x", "x.x.x", "x.x.x", ".x.x."] };
    return [0, 1, 2, 3, 4].map((y) => [...word].map((ch) => F[ch][y]).join(".").replace(/x/g, c));
  };

  const P = {};
  // ---- Space Opera ----
  P.fighter = [
    ["...nn......", "...nNnn....", "oy.nnnnnmm.", "yonnnnnnnnc", "oy.nnnnnmm.", "...nNnn....", "...nn......"],
    ["...nn......", "...nNnn....", "yo.nnnnnmm.", "oynnnnnnnnc", "yo.nnnnnmm.", "...nNnn....", "...nn......"]];
  P.dreadnought = [[
    "......mm......mm..............",
    "......nn......nn..............",
    "...mmmnnmmmmmmnnmmmmmm........",
    "cnnnnnnnnnnnnnnnnnnnnnnnmmmm..",
    "cnnNnnNnnNnnNnnNnnNnnnnnnnnnmm",
    "cnnnnnnnnnnnnnnnnnnnnnnnnnnmm.",
    "..NNNNNNNNNNNNNNNNNNNNNNNN...."]];
  P.laser = [["rrrrrrr"]];
  P.suns = [["..yy......oo...", ".yyyy....oooo..", "yyyyyy..oooooo.", "yyyyyy..oooooo.", ".yyyy....oooo..", "..yy......oo..."]];
  P.pilot = person("B", "s", "o", "o", "k", ["......"]);
  // ---- Star Explorers ----
  P.explorer = [
    ["......cccc......", "....mmmmmmmm....", "cuummmmmmmmmmmw.", "cuummmmuummmmmmw", "cuummmmmmmmmmmw.", "....mmmmmmmm....", "......cccc......"],
    ["......cccc......", "....mmmmmmmm....", "ucummmmmmmmmmmw.", "ucummmmuummmmmmw", "ucummmmmmmmmmmw.", "....mmmmmmmm....", "......cccc......"]];
  P.streak = [["wwwwmmnn"]];
  P.crewred = person("k", "s", "r", "k", "k");
  P.crewgold = person("b", "s", "y", "k", "k");
  P.crewblue = person("Y", "d", "u", "k", "k");
  P.beam = [
    ["..c..", ".w.c.", "..c..", "c...w", "..w..", ".c.c.", "..c..", "w...c", "..c..", ".c.w.", "..c.."],
    [".c.w.", "..c..", "w...c", "..c..", ".c.c.", "..w..", "c...c", "..c..", ".w.c.", "..c..", "c...w"]];
  // ---- Fleet in Exile ----
  P.freighter = [["..mm............", "..mm....nnnn....", "bbbbbbbbbbbbbbm.", "BbbBbbBbbBbbbbbm", "bbbbbbbbbbbbbbm.", "..NN....NN......"]];
  P.tug = [["...nn....", "..nnnn...", "onnnnnnnm", "onNnNnnnm", ".NNNNNNN."]];
  P.liner = [["...wwwwww.....", ".wwccwwccwwww..", "owwwwwwwwwwwwwm", "owwNwwNwwNwwwm.", "..NNNNNNNNNN..."]];
  P.carrier = [[
    "............mmmm..................",
    "............mnnm..................",
    "mmmmmmmmmmmmnnnnmmmmmmmmmmmmmmmm..",
    "nNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNnnm",
    "nnyknnnnnnnnnnnnnnnnnnnnnnnnnnnnnm",
    "nNNNNNNNNNNNNNNNNNNNNNNNNNNNNNNnnm",
    "mmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmm..",
    "....NNNN..............NNNN........"]];
  P.dart = [["..n....", "o.nnn..", "ynnnnnw", "o.nnn..", "..n...."], ["..n....", "y.nnn..", "onnnnnw", "y.nnn..", "..n...."]];
  // ---- Alien Invasion ----
  P.alien = [
    ["..lllll..", ".lllllll.", "llkllklll", "lllllllll", ".lllllll.", "l.l.l.l.l", "l.l.l.l.l"],
    ["..lllll..", ".lllllll.", "llkllklll", "lllllllll", ".lllllll.", ".l.l.l.l.", ".l.l.l.l."]];
  P.ufo = [
    ["......cc........", ".....cccc.......", "...mmmmmmmmm....", "mmmmymmymmymmmm.", "..NNNNNNNNNNN...", "....y.y.y.y.....", "...y.y.y.y.y...."],
    ["......cc........", ".....cccc.......", "...mmmmmmmmm....", "mmmmmymmymmymmm.", "..NNNNNNNNNNN...", ".....y.y.y......", "....y.y.y.y....."]];
  P.cow = [
    [".........kk.", "wkkwwwwkwkkw", "wwkwwwwwwkwp", "wwwwkkwwwww.", ".wwwwwwwww..", ".k.k...k.k.."],
    [".........kk.", "wkkwwwwkwkkw", "wwkwwwwwwkwp", "wwwwkkwwwww.", ".wwwwwwwww..", "..k.k.k.k..."]];
  // ---- Mission Control ----
  P.rocket = [
    ["...r...", "..rwr..", "..www..", ".wwuww.", ".wwuww.", ".wwwww.", ".wwwww.", "rwwwwwr", "rrwwwrr", "r.ooo.r", "..yoy..", "...y..."],
    ["...r...", "..rwr..", "..www..", ".wwuww.", ".wwuww.", ".wwwww.", ".wwwww.", "rwwwwwr", "rrwwwrr", "r.yoy.r", "..oyo..", "..o.o.."]];
  P.satellite = [["uiuiu...uiuiu", "uiuiummmuiuiu", "uiuiumymuiuiu", "uiuiummmuiuiu", "uiuiu...uiuiu"]];
  P.station = [["....uiu......uiu....", "....uiu......uiu....", "mmmmmmmmmmmmmmmmmmmm", "mnnmmwwmmnnmmwwmmnnm", "mmmmmmmmmmmmmmmmmmmm", "....uiu......uiu....", "....uiu......uiu...."]];
  P.astronaut = [["..www...", ".wcccw..", ".wcccw..", "wwwwwww.", "wwwrwwwm", "wwwwwww.", ".ww.ww..", ".ww.ww.."]];
  P.puff = [[".mm.", "mmmm", ".mm."]];
  // ---- Robots ----
  P.treadbot = [
    ["..r.....", ".mmmm...", ".mcmcm..", ".mmmm...", "nnnnnn..", "nmmmmn..", "nnnnnn..", "kNkNkN..", ".kkkk..."],
    ["..y.....", ".mmmm...", ".mcmcm..", ".mmmm...", "nnnnnn..", "nmmmmn..", "nnnnnn..", "NkNkNk..", ".kkkk..."]];
  P.boxbot = [
    ["...r....", "...n....", ".uuuuu..", ".uyuyu..", ".uuuuu..", ".uwwwu..", "nuuuuun.", "n.uuu.n.", "..u.u...", "..u.u...", ".kk.kk.."],
    ["...y....", "...n....", ".uuuuu..", ".uyuyu..", ".uuuuu..", ".uwwwu..", "nuuuuun.", "n.uuu.n.", "..u..u..", ".u...u..", ".kk..kk."]];
  P.jetbot = [
    [".mmm....", "mcmcm...", ".mmm....", "nmmmn...", "nmmmn...", ".m.m....", ".o.o....", "..y....."],
    [".mmm....", "mcmcm...", ".mmm....", "nmmmn...", "nmmmn...", ".m.m....", ".y.y....", ".o.o...."]];
  // ---- Couch Night ----
  P.couch = [["..OOOOOOOOOOOO..", ".OooooooooooooO.", "OOooooooooooooOO", "OOOOOOOOOOOOOOOO", "OOooooooooooooOO", "OOOOOOOOOOOOOOOO", ".B............B."]];
  P.tv = [
    ["..k...k...", "...k.k....", "NNNNNNNNNN", "NcccwccccN", "NccccccccN", "NccccccwcN", "NNNNNNNNNN", ".N......N."],
    ["..k...k...", "...k.k....", "NNNNNNNNNN", "NuuuuuuwuN", "NuwuuuuuuN", "NuuuuuuuuN", "NNNNNNNNNN", ".N......N."]];
  P.popcorn = [["w.w", "ywy", ".w."]];
  P.snacker = person("y", "s", "r", "u", "k");
  P.dog = [
    [".......bb.", "b......bkb", ".bbbbbbbb.", ".bbbbbbb..", ".b.b..b.b."],
    [".......bb.", ".b.....bkb", ".bbbbbbbb.", ".bbbbbbb..", "..b.bb.b.."]];
  // ---- City Sitcom ----
  P.opensign = [text("OPEN", "h"), text("OPEN", "N")];
  P.pigeon = [["...nn..", "..nnkn.", ".nnnnny", "nnnnn..", "..y.y.."], ["...nn..", "..nnkn.", ".nnnnny", "nnnnn..", ".y..y.."]];
  P.flapper = [["n.....n", "nn...nn", ".nnnnn.", "..nnky.", "...n..."], [".......", ".......", "nnnnnnn", "..nnky.", "...n..."]];
  P.commuter = person("k", "d", "v", "N", "k");
  P.neighbour = person("o", "s", "g", "B", "k", ["..o...", ".ooo.."]);
  // ---- Saturday Morning ----
  P.loop = [[".yy.", "y..y", "y..y", ".yy."]];
  P.bars = [["NNNNNNNNNNNN", "NwycgprurwyN", "NwycgprurwyN", "NwycgprurwyN", "NuNvNkNwNiNN", "NNNNNNNNNNNN", ".N........N."],
    ["NNNNNNNNNNNN", "NwycgprurwyN", "NwycgprurwyN", "NNNNNNNNNNNN", "NuNvNkNwNiNN", "NNNNNNNNNNNN", ".N........N."]];
  P.beanbag = [["...hh.....", "..hssh....", "...ss.....", "..ggggs...", ".vvggvvv..", "vvvvvvvvv.", "vvvvvvvvvv", ".vvvvvvvv."].map((r) => r.replace(/h/g, "b"))];
  P.toon = [
    ["..w...w..", ".wkw.wkw.", ".wwwwwww.", "wwkwwwkww", "wwwwrwwww", ".wwwwwww.", "..uuuuu..", "..u...u..", ".kk...kk."],
    ["..w...w..", ".wkw.wkw.", ".wwwwwww.", "wwkwwwkww", "wwwwrwwww", ".wwwwwww.", "..uuuuu..", "...u.u...", "..kk.kk.."]];
  // ---- Laugh Track ----
  P.ha = [text("HA", "h")];
  P.onair = [["..kkkkkk..", ".krrrrrrk.", "krrwrrrrrk", "krrrrrrrrk", ".krrrrrrk.", "..kkkkkk.."], ["..kkkkkk..", ".kRRRRRRk.", "kRRRRRRRRk", "kRRRRRRRRk", ".kRRRRRRk.", "..kkkkkk.."]];
  P.audience = [
    [".bb..kk..yy..BB..oo..kk.", "bssbkssksssyBssBossokssk", ".ss..ss..ss..ss..ss..ss.", "rrrruuuuggggvvvvrrrruuuu", "rrrruuuuggggvvvvrrrruuuu"],
    ["......kk.......BB.......", ".bb.kssk.yy.BssB.oo..kk.", "bssb.ss.sssy.ss.ossokssk", "rrrruuuuggggvvvvrrrruuuu", "rrrruuuuggggvvvvrrrruuuu"]];
  // ---- Arcade ----
  P.cabinet = [
    ["vvvvvvvvvv", "vhhhhhhhhv", "vkkkkkkkkv", "vkgkkkykkv", "vkkkkkkkkv", "vkkrkkkkkv", "vvvvvvvvvv", "vvkrkkykvv", "vvvvvvvvvv", "vvvvvvvvvv", "vvvvvvvvvv", "vv......vv"],
    ["vvvvvvvvvv", "vNNNNNNNNv", "vkkkkkkkkv", "vkkgkkkykv", "vkkkkkkkkv", "vkrkkkkkkv", "vvvvvvvvvv", "vvkrkkykvv", "vvvvvvvvvv", "vvvvvvvvvv", "vvvvvvvvvv", "vv......vv"]];
  P.coin = [[".yy.", "yYyy", "yYyy", ".yy."], [".y.", "yYy", "yYy", ".y."]];
  P.oneup = [text("1UP", "l")];
  P.gamer = person("h", "s", "k", "i", "w", ["......", ".kkk.."]);
  // ---- Dungeon Crawl ----
  P.knight = [
    ["..r....", ".mmm...", ".mkm...", ".mmm...", "unnnm..", "uumnmm.", "unnnm..", ".nnn...", ".n.n...", ".n.n...", ".N.N..."],
    ["..r....", ".mmm...", ".mkm...", ".mmm...", "unnnm..", "uumnmm.", "unnnm..", ".nnn...", "..nn...", "..nn...", "..NN..."]];
  P.wizard = [
    ["...v.....", "..vvv....", ".vvvvv..c", "..sss...b", "..www...b", ".vvvvvs.b", ".vvvvv..b", ".vvvvv..b", ".vvvvv..b", "vv...vv.."],
    ["...v.....", "..vvv....", ".vvvvv..c", "..sss...b", "..www...b", ".vvvvvs.b", ".vvvvv..b", ".vvvvv..b", "..vvvv..b", ".vv.vv..."]];
  P.rogue = person("G", "s", "G", "B", "B", ["......", ".GG..."]);
  P.dragon = [
    ["....rr..........", "...rRRr.......rr", "..rRRRRr.....rrk", "rrrrrrrrrrrrrrry", "..rrrrrrrrrrrr..", "...r..r..r..r..."],
    ["................", "................", "rrrrrrrrrrr..rr.", "..rrrrrrrrrrrrrk", "..rRRRRrrrrrr..y", "...rRRr.r..r...."]];
  P.potion = [["..n..", "..m..", ".rrr.", "rrwrr", "rrrrr", ".rrr."]];
  // ---- Neon City ----
  P.rain = [["c", "c", "i"]];
  P.hovercar = [["....hhhh....", "..hhccchh...", "hhhhhhhhhhhh", "hkhhhhhhhhkh", "..hh.hh.hh..", "..c..c...c.."],
    ["....hhhh....", "..hhccchh...", "hhhhhhhhhhhh", "hkhhhhhhhhkh", "..hh.hh.hh..", "...c...c..c."]];
  P.hooded = person("i", "c", "i", "k", "h", ["......", ".ii..."]);
  P.neonsign = [text("NEO", "h"), text("NEO", "N")];
  // ---- Pixel Racer ----
  P.racecar = [["....rrrrr.....", "...rrrccrr....", "rrrrrrrrrrrrr.", "rwrrrrrrrrrrrr", "rrrrrrrrrrrrrr", ".kmk.....kmk..", ".kkk.....kkk.."],
    ["....rrrrr.....", "...rrrccrr....", "rrrrrrrrrrrrr.", "rwrrrrrrrrrrrr", "rrrrrrrrrrrrrr", ".kkk.....kkk..", ".kmk.....kmk.."]];
  P.blimp = [["....mmmmmmmmmmmm....", "..mmmmmmmmmmmmmmmm..", "rmmyyyyyyyyyyyymmmm.", "rmmyyyyyyyyyyyymmmmm", "rmmmmmmmmmmmmmmmmmm.", "..mmmmmmmmmmmmmmmm..", ".......nnnn........."]];
  P.checker = [["n.......", "nkwkwkw.", "nwkwkwk.", "nkwkwkw.", "n.......", "n.......", "n.......", "n......."],
    ["n.......", "n.kwkwkw", "n.wkwkwk", "n.kwkwkw", "n.......", "n.......", "n.......", "n......."]];
  // ---- Deep Sea ----
  P.fish = [["y.yyyy.", "yyyyyky", "y.yyyy."], [".yyyyy.", "yyyyyky", ".yyyyy."]];
  P.whale = [[
    "..........................",
    "uu..........uuuuuuuu......",
    ".uu......uuuuuuuuuuuuu....",
    "..uuu..uuuuuuuuuuuuuuuuu..",
    "...uuuuuuuuuuuuuuuuuuukuu.",
    "..uuu.uuuuuuuuuuuuuuuuuuuu",
    ".uu....cccccccccccccccccc..",
    "uu.......cccccccccccccc...."]];
  P.bubble = [[".c.", "c.c", ".c."]];
  P.sub = [["......yy........", ".....yyy........", "..yyyyyyyyyyyy..", "oyyycyycyycyyyy.", "oyyyyyyyyyyyyyyy", "..yyyyyyyyyyyy..", "................"]];
  P.seaweed = [["..g..", ".g...", "..g..", "...g.", "..g..", ".gG..", "..g..", "..gG.", ".Gg..", "..g..", ".gg.."],
    ["...g.", "..g..", ".g...", "..g..", "...g.", "..Gg.", "..g..", ".Gg..", "..gG.", "..g..", ".gg.."]];
  // ---- Jurassic Dawn ----
  P.longneck = [[
    "..............gg..",
    ".............gggk.",
    ".............gg...",
    "............gg....",
    "...........gg.....",
    "....gggggggg......",
    "..gggggggggg......",
    ".ggggGggGgggg.....",
    "gg.gggggggggg.....",
    "g...gg.gg..gg.....",
    "....gg.gg..gg....."],
    [
    "..............gg..",
    ".............gggk.",
    ".............gg...",
    "............gg....",
    "...........gg.....",
    "....gggggggg......",
    "..gggggggggg......",
    ".ggggGggGgggg.....",
    "gg.gggggggggg.....",
    "g....gg.gg.gg.....",
    ".....gg.gg.gg....."]];
  P.ptero = [["o.........o.", "oo.......oo.", ".oooooooooo.", "....ooooooOk", ".....o..o..."],
    ["............", "............", "oooooooooooo", "....ooooooOk", ".....o..o..."]];
  P.volcano = [
    ["....n.n.....", ".....n......", "....rorr....", "...BbBBbB...", "..BbbBbbbB..", ".BbbbbBbbbB.", "BbbBbbbbBbbB", "BBBBBBBBBBBB"],
    [".....n.n....", "....n.......", "....oroo....", "...BbBBbB...", "..BbbBbbbB..", ".BbbbbBbbbB.", "BbbBbbbbBbbB", "BBBBBBBBBBBB"]];
  P.raptor = [["........gg.", ".......ggkg", "g.....gggg.", ".gggggggg..", "..gggggg...", "...g..g....", "..g...gg..."],
    ["........gg.", ".......ggkg", ".g....gggg.", "g.gggggggg.", "..gggggg...", "...g.g.....", "...gg.g...."]];
  // ---- Wild West ----
  P.tumble = [[".bb.b.", "b.bb.b", ".b..bb", "bb.b..", "b.bb.b", ".b.bb."], ["b.bb..", ".b..bb", "bb.b.b", ".bb.b.", "b..b.b", ".bb.b."]];
  P.rider = [
    ["....bbb.......", "...bbbbb......", "....sss.......", "....rrr.....bb", "...rrrrbbbbbbk", "....BBbbbbbbb.", "...bbbbbbbbb..", "...b.b...b.b..", "..b...b.b...b."],
    ["....bbb.......", "...bbbbb......", "....sss.......", "....rrr.....bb", "...rrrrbbbbbbk", "....BBbbbbbbb.", "...bbbbbbbbb..", "....bb...bb...", "....b.b.b.b..."]];
  P.buzzard = [["b.......b", "bb.....bb", ".bbbbbbb.", "...bbbrb.", "....b...."], [".........", ".........", "bbbbbbbbb", "...bbbrb.", "....b...."]];
  P.cactus = [["...g...", "..ggg..", "g.ggg..", "g.ggg.g", "ggggg.g", "..ggggg", "..ggg..", "..ggg..", "..ggg..", ".zzzzz."]];
  // ---- Pirate Cove ----
  P.galleon = [
    ["......k.......", ".....wwww.....", ".....wwww.....", "....wwwwww....", "......b.......", "...wwwwwww....", "......b.......", "BbbbbbbbbbbbbB", ".BbbbbbbbbbbB.", "..BBBBBBBBBB.."],
    ["......k.......", ".....wwwww....", ".....wwwww....", "....wwwwwww...", "......b.......", "...wwwwwwww...", "......b.......", "BbbbbbbbbbbbbB", ".BbbbbbbbbbbB.", "..BBBBBBBBBB.."]];
  P.parrot = [["...rr.", "..rrky", "..rrr.", ".ggrr.", "gguu..", "u....."], ["...rr.", "..rrky", "uggrr.", "u.grr.", "..uu..", "......"]];
  P.chest = [[".bbbbbbb.", "bBBBBBBBb", "byyyyyyyb", "bbbbybbbb", "bbbbbbbbb", "bBBBBBBBb", ".bbbbbbb."]];
  P.wave = [["..cc....", ".cuucc..", "cuuuuucc"], [".cc.....", "cuucc...", "uuuuuccc"]];
  // ---- Haunted Manor ----
  P.manor = [
    ["......kk........", ".....kkkk.......", "....kNNNNk......", "...kNNNNNNk.....", "..kNyNNNyNNk....", "..NNNNNNNNNN....", "..NyNNkkNNyN....", "..NNNNkkNNNN....", "..NNNNkkNNNN...."],
    ["......kk........", ".....kkkk.......", "....kNNNNk......", "...kNNNNNNk.....", "..kNkNNNyNNk....", "..NNNNNNNNNN....", "..NyNNkkNNkN....", "..NNNNkkNNNN....", "..NNNNkkNNNN...."]];
  P.lantern = [["..k..", ".kyk.", "kyoyk", ".kyk.", "..k.."], ["..k..", ".kok.", "koyok", ".kok.", "..k.."]];
  // ---- Medieval Faire ----
  P.castle = [
    [".r.........r.....", ".rr........rr....", ".n.........n.....", "nnn.n.n.n.nnn....", "nmnnnnnnnnnmn....", "nmnmmmmmmmnmn....", "nmnmmkkmmmnmn....", "nmnmkkkkmmnmn....", "nnnnkkkknnnnn...."],
    [".r.........r.....", "..rr........rr...", ".n.........n.....", "nnn.n.n.n.nnn....", "nmnnnnnnnnnmn....", "nmnmmmmmmmnmn....", "nmnmmkkmmmnmn....", "nmnmkkkkmmnmn....", "nnnnkkkknnnnn...."]];
  P.jouster = [
    ["...m..........", "..mmm.........", "..mkm.......ww", "..mmmnnnnnnnnw", ".uumm....bbbbk", "...BBbbbbbbbb.", "...bbbbbbbbb..", "...b.b...b.b..", "..b...b.b...b."],
    ["...m..........", "..mmm.........", "..mkm.......ww", "..mmmnnnnnnnnw", ".uumm....bbbbk", "...BBbbbbbbbb.", "...bbbbbbbbb..", "....bb...bb...", "....b.b.b.b..."]];
  P.juggler = [
    ["r...y..", "...u...", ".hh....", "hssh...", ".ss....", "vyvy...", "vyvys..", "svy....", ".vy....", ".yv....", ".v.y...", "k..k..."].map((r) => r.replace(/h/g, "o")),
    ["..u....", "y...r..", ".hh....", "hssh...", ".ss....", "vyvy...", "vyvys..", "svy....", ".vy....", ".yv....", ".v.y...", "k..k..."].map((r) => r.replace(/h/g, "o"))];
  // ---- Cat Office ----
  P.cat = [["m.m.......", "mmm......m", "mlm.....m.", "mmmmmmmmm.", ".mmmmmmm..", ".m.m..m.m."], ["m.m.......", "mmm.....m.", "mlm......m", "mmmmmmmmm.", ".mmmmmmm..", "..m.mm.m.."]];
  P.napper = [["..........", "..o.o.....", ".ooooooo..", "ooOooooooo", "oooooooOoo"], ["..........", "..o.o.....", ".ooooooo..", "ooOooooooo", "oooooooOoo"].map((r, y) => y === 2 ? ".oooooooo." : r)];
  P.yarn = [[".pp.", "pPpp", "ppPp", ".pp."], [".pp.", "ppPp", "pPpp", ".pp."]];
  P.mug = [[".w.w..", "w.w...", "mmmmm.", "mrrrmm", "mrrrm.m", "mmmmmm", "mmmmm."], ["w.w...", ".w.w..", "mmmmm.", "mrrrmm", "mrrrm.m", "mmmmmm", "mmmmm."]];
  // ---- Coffee Shop ----
  P.cup = [["..w.w...", ".w.w....", "........", "wwwwwww.", "wbbbbbww", "wwwwwww.", ".wwwww..", "..zzz..."], [".w.w....", "..w.w...", "........", "wwwwwww.", "wbbbbbww", "wwwwwww.", ".wwwww..", "..zzz..."]];
  P.bean = [[".BB", "BbB", "BB."]];
  P.cart = [["..rwrwrwr...", "..r.....r...", "..r.....r...", "bbbbbbbbbbb.", "bzzzzzzzzzb.", "bbbbbbbbbbbb", "..kk...kk..."]];
  P.barista = person("B", "d", "G", "k", "k");
  P.croissant = [["..oo.oo..", ".oOooOoo.", "ooOoooOoo", ".o.....o."]];
  // ---- Synthwave ----
  P.stripesun = [["....hhhhhh....", "..hhhhhhhhhh..", ".hhhhhhhhhhhh.", "oooooooooooooo", "..............", "oooooooooooooo", "yyyyyyyyyyyyyy", "..............", ".yyyyyyyyyyyy."]];
  P.sportscar = [["....hhhhh.....", "..hhcccchh....", "hhhhhhhhhhhhhh", "hhhhhhhhhhhhhy", ".kck......kck.", "..k........k.."],
    ["....hhhhh.....", "..hhcccchh....", "hhhhhhhhhhhhhh", "hhhhhhhhhhhhhy", ".kkk......kkk.", ".kck......kck."]];
  P.palm = [[".gg..gg.", "gggggggg", "g..bb..g", "...b....", "...b....", "....b...", "....b...", "....b...", "...bb..."]];
  // ---- Kaiju ----
  P.kaiju = [
    ["......ttt..", ".....tttkt.", ".....tttttw", "..l..tttt..", ".lttttttt..", "lttttttttt.", "tt.tttttts.", "t..tttttt..", "...tt..tt..", "...tt..tt..", "..ttt.ttt.."],
    ["......ttt..", ".....tttkt.", ".....tttttw", ".l...tttt..", "lttttttttt.", "ltttttttt..", "tt.tttttts.", "t..tttttt..", "...tt...tt.", "..tt....tt.", "..ttt..ttt."]];
  P.tank = [["...GGG.....", "..GGGGGkkkk", "GGGGGGGG...", "kNkNkNkNk..", ".kkkkkkk..."], ["...GGG.....", "..GGGGGkkkk", "GGGGGGGG...", "NkNkNkNkN..", ".kkkkkkk..."]];
  P.copter = [["kkkkkkk....", "...k.......", "n.nnnnn....", "nnnnnccn...", "...nnnnn...", "..k...k....", ".kkkkkkk..."], [".kkkkk.....", "...k.......", "n.nnnnn....", "nnnnnccn...", "...nnnnn...", "..k...k....", ".kkkkkkk..."]];
  // ---- Pixel Garden ----
  P.snail = [["....ooo.....", "...oOOOo....", "..oOoooOo...", "..oOoOoOo.kk", "..oooOooo.z.", "zzzzzzzzzzz."]];
  P.flower = [[".p.p.", "ppypp", ".p.p.", "..g..", ".gg..", "..g..", "..g.."]];
  P.bee = [["..cc..", "..cc..", "yky...", "ykyky."], ["......", "..cc..", "ykykcc", "ykyky."]];
  P.butterfly = [["v.....v", "vv...vv", "vvvkvvv", ".v.k.v.", "v.....v"], ["...k...", ".vvkvv.", "..vkv..", "...k...", "......."]];

  const scenes = {
    spaceopera: { label: "Space Opera", champ: "fighter", shot: "r",
      sky: [{ s: "fighter", scale: 2, dur: 9, y: 14, n: 2 }, { s: "dreadnought", scale: 2, dur: 70, y: 34 }, { s: "laser", scale: 2, dur: 2.6, y: 10, n: 4 }],
      deco: [{ s: "suns", scale: 3, at: "right" }], street: [{ s: "pilot", scale: 2, dur: 30 }] },
    explorers: { label: "Star Explorers", champ: "explorer", shot: "c",
      sky: [{ s: "explorer", scale: 2, dur: 16, y: 30 }, { s: "streak", scale: 2, dur: 1.8, y: 6, n: 5 }],
      deco: [{ s: "beam", scale: 3, at: "left" }],
      street: [{ s: "crewred", scale: 2, dur: 28 }, { s: "crewgold", scale: 2, dur: 32 }, { s: "crewblue", scale: 2, dur: 36 }] },
    fleet: { label: "Fleet in Exile", champ: "dart", shot: "y",
      sky: [{ s: "carrier", scale: 2, dur: 80, y: 30 }, { s: "freighter", scale: 2, dur: 50, y: 8 }, { s: "tug", scale: 2, dur: 46, y: 18 },
        { s: "liner", scale: 2, dur: 54, y: 50 }, { s: "dart", scale: 2, dur: 7, y: 12, n: 3 }] },
    invasion: { label: "Alien Invasion", champ: "alien", shot: "l",
      sky: [{ s: "alien", scale: 2, dur: 18, y: 8, n: 4, wobble: true }, { s: "ufo", scale: 2, dur: 34, y: 40 }],
      street: [{ s: "cow", scale: 2, dur: 40 }, { s: "cow", scale: 2, still: 0.7 }] },
    mission: { label: "Mission Control", champ: "rocket", shot: "o",
      sky: [{ s: "satellite", scale: 2, dur: 40, y: 10 }, { s: "station", scale: 2, dur: 90, y: 40 }, { s: "astronaut", scale: 2, dur: 50, y: 22, float: true }],
      deco: [{ s: "rocket", scale: 3, at: "left" }], rise: { s: "puff", n: 8, scale: 2 } },
    robots: { label: "Robots", champ: "jetbot", shot: "c",
      sky: [{ s: "jetbot", scale: 2, dur: 20, y: 20, n: 2, float: true }],
      street: [{ s: "treadbot", scale: 2, dur: 36 }, { s: "boxbot", scale: 2, dur: 44 }, { s: "boxbot", scale: 2, still: 0.75, re: { u: "o" } }] },
    couch: { label: "Couch Night", champ: "snacker", shot: "y",
      deco: [{ s: "tv", scale: 3, at: "left" }], fall: { s: "popcorn", n: 12, scale: 2 },
      street: [{ s: "couch", scale: 2, still: 0.4 }, { s: "snacker", scale: 2, dur: 30 }, { s: "dog", scale: 2, dur: 22 }] },
    sitcom: { label: "City Sitcom", champ: "neighbour", shot: "h",
      deco: [{ s: "opensign", scale: 3, at: "left" }], sky: [{ s: "flapper", scale: 2, dur: 16, y: 20, n: 3, wobble: true }],
      street: [{ s: "commuter", scale: 2, dur: 26 }, { s: "neighbour", scale: 2, dur: 34 }, { s: "pigeon", scale: 2, dur: 60 }] },
    saturday: { label: "Saturday Morning", champ: "toon", shot: "p",
      deco: [{ s: "bars", scale: 3, at: "left" }], fall: { s: "loop", n: 16, scale: 2, multi: [{}, { y: "p" }, { y: "g" }, { y: "o" }, { y: "u" }] },
      street: [{ s: "beanbag", scale: 2, still: 0.3 }, { s: "toon", scale: 2, dur: 26, hop: true }] },
    laughtrack: { label: "Laugh Track", champ: "ha", shot: "h",
      rise: { s: "ha", n: 10, scale: 2, multi: [{}, { h: "y" }, { h: "c" }, { h: "l" }] }, deco: [{ s: "onair", scale: 3, at: "left" }],
      street: [{ s: "audience", scale: 2, still: 0.35 }, { s: "audience", scale: 2, still: 0.62 }] },
    arcade: { label: "Arcade", champ: "oneup", shot: "l",
      deco: [{ s: "cabinet", scale: 3, at: "left" }], fall: { s: "coin", n: 12, scale: 2 }, sky: [{ s: "oneup", scale: 2, dur: 14, y: 20, n: 2 }],
      street: [{ s: "gamer", scale: 2, dur: 30 }] },
    dungeon: { label: "Dungeon Crawl", champ: "dragon", shot: "o",
      sky: [{ s: "dragon", scale: 2, dur: 22, y: 20, wobble: true }], fall: { s: "potion", n: 8, scale: 2, multi: [{}, { r: "u" }, { r: "g" }] },
      street: [{ s: "knight", scale: 2, dur: 34 }, { s: "wizard", scale: 2, dur: 40 }, { s: "rogue", scale: 2, dur: 28 }] },
    neoncity: { label: "Neon City", champ: "hovercar", shot: "h",
      fall: { s: "rain", n: 30, scale: 2, straight: true }, sky: [{ s: "hovercar", scale: 2, dur: 12, y: 16, n: 3 }],
      deco: [{ s: "neonsign", scale: 3, at: "left" }], street: [{ s: "hooded", scale: 2, dur: 40 }] },
    racer: { label: "Pixel Racer", champ: "racecar", shot: "y",
      sky: [{ s: "blimp", scale: 2, dur: 70, y: 20 }], deco: [{ s: "checker", scale: 3, at: "left" }],
      street: [{ s: "racecar", scale: 2, dur: 6 }, { s: "racecar", scale: 2, dur: 7, re: { r: "u" } }, { s: "racecar", scale: 2, dur: 8, re: { r: "g" } }] },
    deepsea: { label: "Deep Sea", champ: "sub", shot: "c",
      sky: [{ s: "fish", scale: 2, dur: 15, y: 12, n: 4, wobble: true }, { s: "whale", scale: 2, dur: 60, y: 30 }],
      rise: { s: "bubble", n: 16, scale: 2 }, deco: [{ s: "seaweed", scale: 3, at: "left" }],
      street: [{ s: "sub", scale: 2, dur: 50 }] },
    jurassic: { label: "Jurassic Dawn", champ: "raptor", shot: "o",
      sky: [{ s: "ptero", scale: 2, dur: 18, y: 14, n: 2, wobble: true }], deco: [{ s: "volcano", scale: 3, at: "left" }],
      street: [{ s: "longneck", scale: 2, dur: 70 }, { s: "raptor", scale: 2, dur: 14 }] },
    wildwest: { label: "Wild West", champ: "rider", shot: "y",
      sky: [{ s: "buzzard", scale: 2, dur: 24, y: 14, n: 2, wobble: true }], deco: [{ s: "cactus", scale: 3, at: "left" }, { s: "sun", scale: 3, at: "right" }],
      street: [{ s: "tumble", scale: 2, dur: 10, hop: true }, { s: "rider", scale: 2, dur: 30 }] },
    pirates: { label: "Pirate Cove", champ: "galleon", shot: "w",
      sky: [{ s: "galleon", scale: 2, dur: 60, y: 26 }, { s: "parrot", scale: 2, dur: 14, y: 10, wobble: true }],
      street: [{ s: "wave", scale: 2, dur: 20 }, { s: "wave", scale: 2, dur: 26 }, { s: "chest", scale: 2, still: 0.6 }, { s: "crab", scale: 2, dur: 40 }] },
    haunted: { label: "Haunted Manor", champ: "ghost", shot: "c",
      sky: [{ s: "bat", scale: 2, dur: 14, y: 20, n: 3, wobble: true }, { s: "ghost", scale: 2, dur: 30, y: 40, float: true }],
      deco: [{ s: "manor", scale: 3, at: "left" }], street: [{ s: "lantern", scale: 2, dur: 40, hop: true }] },
    faire: { label: "Medieval Faire", champ: "jouster", shot: "y",
      deco: [{ s: "castle", scale: 3, at: "left" }], fall: { s: "petal", n: 10, scale: 2, multi: [{}, { p: "y" }, { p: "u" }] },
      street: [{ s: "jouster", scale: 2, dur: 24 }, { s: "juggler", scale: 2, still: 0.7 }] },
    cats: { label: "Cat Office", champ: "cat", shot: "p",
      deco: [{ s: "mug", scale: 3, at: "left" }],
      street: [{ s: "cat", scale: 2, dur: 26 }, { s: "cat", scale: 2, dur: 34, re: { m: "o", l: "y" } }, { s: "napper", scale: 2, still: 0.55 }, { s: "yarn", scale: 2, dur: 18, hop: true }] },
    coffee: { label: "Coffee Shop", champ: "barista", shot: "B",
      deco: [{ s: "cup", scale: 3, at: "left" }], fall: { s: "bean", n: 12, scale: 2 }, sky: [{ s: "croissant", scale: 2, dur: 30, y: 24, float: true }],
      street: [{ s: "cart", scale: 2, still: 0.65 }, { s: "barista", scale: 2, dur: 30 }] },
    synthwave: { label: "Synthwave", champ: "sportscar", shot: "h",
      deco: [{ s: "stripesun", scale: 3, at: "right" }],
      street: [{ s: "sportscar", scale: 2, dur: 8 }, { s: "palm", scale: 2, still: 0.25 }, { s: "palm", scale: 2, still: 0.8 }] },
    kaiju: { label: "Kaiju", champ: "kaiju", shot: "c",
      sky: [{ s: "copter", scale: 2, dur: 20, y: 14, n: 2 }],
      street: [{ s: "kaiju", scale: 2, dur: 80 }, { s: "tank", scale: 2, dur: 30 }, { s: "tank", scale: 2, dur: 36 }] },
    garden: { label: "Pixel Garden", champ: "bee", shot: "y",
      sky: [{ s: "bee", scale: 2, dur: 16, y: 20, n: 3, wobble: true }, { s: "butterfly", scale: 2, dur: 28, y: 40, n: 2, float: true }],
      street: [{ s: "snail", scale: 2, dur: 120 }, { s: "flower", scale: 2, still: 0.2 }, { s: "flower", scale: 2, still: 0.45, re: { p: "y", y: "r" } },
        { s: "flower", scale: 2, still: 0.8, re: { p: "u" } }] },
  };
  window.NIGHTDESK_PACKS = { sprites: P, scenes };
})();
