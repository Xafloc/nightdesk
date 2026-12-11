// The brand. Change these two values (and theme.css) to rebrand a copy of Nightdesk.
window.NIGHTDESK_THEME = {
  wordmark: ["Night", "Desk"],          // the second word is drawn in the accent colour
  tagline: "The desk that never closes",
  // Colour themes. Noir is theme.css itself; each other is one file in themes/ that sets the
  // same variables under :root[data-theme="<id>"]. To add one, add a file and a line here.
  themes: [
    { id: "noir", label: "Noir", swatch: "#ff5a1f" },
    { id: "amber", label: "Amber", swatch: "#ffb000" },
    { id: "ice", label: "Ice", swatch: "#2fd5ff" },
    { id: "violet", label: "Violet", swatch: "#b46bff" },
  ],
};

// Applied before the page draws, so there is no flash of the wrong theme. Choices are kept per
// browser: a phone and a desktop may differ.
(function applyLook() {
  const T = window.NIGHTDESK_THEME, root = document.documentElement, get = (k, d) => localStorage.getItem("nightdesk." + k) || d;
  T.apply = function () {
    const theme = get("theme", "noir"), known = T.themes.some((t) => t.id === theme) ? theme : "noir";
    root.dataset.theme = known;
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
  // Seasons, drawn by season.js in the masthead sky and on the street in front of the building.
  // Every day of the year has one.
  T.season = function (d) {
    const m = d.getMonth() + 1, day = d.getDate();
    if ((m === 12 && day === 31) || (m === 1 && day === 1)) return "newyear";
    if (m === 12) return "christmas";
    if (m === 2 && day >= 10 && day <= 14) return "valentine";
    if (m === 3 && day >= 14 && day <= 17) return "stpatrick";
    if (m <= 2 || (m === 3 && day < 20)) return "winter";
    if (m <= 5) return "spring";
    if (m === 7 && day <= 4) return "july4";
    if (m <= 8) return "summer";
    if (m === 10 && day >= 24) return "halloween";
    if (m === 11) {   // the fourth Thursday of November, from the Monday before to the Sunday after
      const first = new Date(d.getFullYear(), 10, 1).getDay(), thu = 1 + ((4 - first + 7) % 7) + 21;
      if (day >= thu - 3 && day <= thu + 3) return "thanksgiving";
    }
    return "autumn";
  };
  T.apply();
})();
