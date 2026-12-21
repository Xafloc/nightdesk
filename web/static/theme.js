// The brand. Change these two values (and theme.css) to rebrand a copy of Nightdesk.
window.NIGHTDESK_THEME = {
  wordmark: ["Night", "Desk"],          // the second word is drawn in the accent colour
  tagline: "The desk that never closes",
  // Colour themes. Noir is theme.css itself; each other is one file in themes/ that sets the
  // same variables under :root[data-theme="<id>"]. To add one, add a file and a line here; a light
  // theme says light: true (the masthead and the Night Office then keep their night colours).
  // "auto" is not a theme: it follows the device, between the chosen day and night themes.
  themes: [
    { id: "noir", label: "Noir", swatch: "#ff5a1f" },
    { id: "amber", label: "Amber", swatch: "#ffb000" },
    { id: "ice", label: "Ice", swatch: "#2fd5ff" },
    { id: "violet", label: "Violet", swatch: "#b46bff" },
    { id: "phosphor", label: "Phosphor", swatch: "#3cff7a" },
    { id: "contrast", label: "High contrast", swatch: "#ffd400" },
    { id: "starwars", label: "Star Wars", swatch: "#fff200" },
    { id: "startrek", label: "Star Trek", swatch: "#ff9900" },
    { id: "galactica", label: "Battlestar Galactica", swatch: "#e8a33d" },
    { id: "paper", label: "Paper", swatch: "#c2410c", light: true },
    { id: "daylight", label: "Daylight", swatch: "#1f5fd1", light: true },
    { id: "ledger", label: "Ledger", swatch: "#1f6b45", light: true },
  ],
};

// Applied before the page draws, so there is no flash of the wrong theme. The theme choice is saved on the
// server too (app.js syncLook, /api/look) so every device starts with it; motion and seasons stay per browser.
(function applyLook() {
  const T = window.NIGHTDESK_THEME, root = document.documentElement, get = (k, d) => localStorage.getItem("nightdesk." + k) || d;
  T.apply = function () {
    const known = T.current();
    root.dataset.theme = known;
    if (T.themes.find((t) => t.id === known).light) root.dataset.light = "1"; else delete root.dataset.light;
    let link = document.getElementById("theme-file");
    if (known === "noir") { if (link) link.remove(); }
    else { if (!link) { link = document.createElement("link"); link.rel = "stylesheet"; link.id = "theme-file"; document.head.appendChild(link); }
      link.href = "/static/themes/" + known + ".css"; }
    // Motion: subtle (default), lively, or off. The system's reduce-motion setting means off unless chosen otherwise.
    const reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    root.dataset.motion = get("motion", reduce ? "off" : "subtle");
    // "on" follows the calendar, "off" shows none, and a season's id shows that one (to preview it).
    const pick = get("seasonal", "on");
    root.dataset.season = pick === "off" ? "" : pick === "on" ? T.season(new Date()) : pick;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) requestAnimationFrame(() => meta.content = getComputedStyle(root).getPropertyValue("--bg").trim() || "#050505");
  };
  // The theme in force: the chosen one, or under "auto" the day or night pick for the device's setting.
  const valid = (id, d, light) => T.themes.some((t) => t.id === id && !!t.light === light) ? id : d;
  T.current = function () {
    const theme = get("theme", "noir");
    if (theme === "auto") return T.prefersDark() ? valid(get("theme_dark", "noir"), "noir", false) : valid(get("theme_light", "paper"), "paper", true);
    return T.themes.some((t) => t.id === theme) ? theme : "noir";
  };
  T.prefersDark = () => !(window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches);
  if (window.matchMedia) matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => { if (get("theme", "noir") === "auto") T.apply(); });
  // Seasons, drawn by season.js in the masthead sky and on the street in front of the building.
  // Every day of the year has one.
  T.season = function (d) {
    const m = d.getMonth() + 1, day = d.getDate();
    if ((m === 12 && day === 31) || (m === 1 && day === 1)) return "newyear";
    if (m === 12) return "christmas";
    if (m === 2 && day >= 10 && day <= 14) return "valentine";
    if (m === 3 && day >= 14 && day <= 17) return "stpatrick";
    if (m <= 2 || (m === 3 && day < 20)) return "winter";
    if (m === 5 && day === 4) return "starwars";   // May the fourth be with you
    if (m <= 5) return "spring";
    if (m === 7 && day <= 4) return "july4";
    if (m <= 8) return "summer";
    if (m === 9 && day === 8) return "startrek";   // the original series first aired on September 8, 1966
    if (m === 9 && day === 17) return "galactica";   // Battlestar Galactica first aired on September 17, 1978
    if (m === 10 && day >= 24) return "halloween";
    if (m === 11) {   // the fourth Thursday of November, from the Monday before to the Sunday after
      const first = new Date(d.getFullYear(), 10, 1).getDay(), thu = 1 + ((4 - first + 7) % 7) + 21;
      if (day >= thu - 3 && day <= thu + 3) return "thanksgiving";
    }
    return "autumn";
  };
  T.apply();
})();
