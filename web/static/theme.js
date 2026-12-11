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
    root.dataset.season = get("seasonal", "on") === "on" ? T.season(new Date()) : "";
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) requestAnimationFrame(() => meta.content = getComputedStyle(root).getPropertyValue("--bg").trim() || "#050505");
  };
  // Seasonal decoration, drawn in the masthead only.
  T.season = function (d) {
    const m = d.getMonth() + 1, day = d.getDate();
    if ((m === 12 && day >= 31) || (m === 1 && day === 1)) return "newyear";
    if (m === 12 || (m === 1 && day <= 6)) return "winter";
    if (m === 10 && day >= 24) return "halloween";
    return "";
  };
  T.apply();
})();
