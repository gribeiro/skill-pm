// PM local board: the System / Light / Dark theme switch. A classic script
// loaded in <head> before app.css, so the saved choice is on <html> before
// the first paint (no flash of the other theme). data-theme="light"|"dark"
// pins the theme (app.css sets color-scheme from it and every token is a
// light-dark() pair); no attribute means follow the OS.
// The theme is per device: a pick here is kept in this browser's
// localStorage ("pm-theme"; for this page only when storage is blocked).
// theme-pref.js also saves each pick as the pref "board.theme", which a
// browser that has no pick of its own follows: before the first paint from
// prefs.js's local copy ("pm-prefs"), later through window.pmTheme.
// From that copy it also sets the hidden Activity rail's class before the
// first paint (activity-rail.js keeps it in step after that).
(function () {
  "use strict";
  var KEY = "pm-theme";
  var PREFS_KEY = "pm-prefs", PREF = "board.theme";
  var CHOICES = ["system", "light", "dark"];
  var root = document.documentElement;
  var memory = null;      // this page's pick when localStorage throws
  var shared = null;      // "board.theme", as theme-pref.js last heard it

  function valid(v) { return CHOICES.indexOf(v) >= 0 ? v : "system"; }

  // This device's own pick, or null.
  function own() {
    try {
      var v = window.localStorage.getItem(KEY);
      return CHOICES.indexOf(v) >= 0 ? v : null;
    } catch (e) { return memory; }
  }

  // prefs.js's local copy of the global prefs, or null.
  function cachedGlobal() {
    try {
      var c = JSON.parse(window.localStorage.getItem(PREFS_KEY) || "null");
      return c && c.layers && c.layers[""] && typeof c.layers[""] === "object" ? c.layers[""] : null;
    } catch (e) { return null; }
  }

  // The shared default from that copy.
  function cachedShared() {
    var g = cachedGlobal(), v = g ? g[PREF] : null;
    return CHOICES.indexOf(v) >= 0 ? v : null;
  }

  function load() { return own() || shared || cachedShared() || "system"; }

  function save(v) {
    memory = v;
    try { window.localStorage.setItem(KEY, v); } catch (e) { /* blocked storage: this page only */ }
  }

  function apply(v) {
    if (v === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", v);
    // The UA reads this before app.css applies; keep it in step.
    var meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.setAttribute("content", v === "system" ? "light dark" : v);
    var btns = document.querySelectorAll("[data-theme-choice]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute("aria-pressed", btns[i].getAttribute("data-theme-choice") === v ? "true" : "false");
    }
  }

  function choose(v) {
    v = valid(v);
    save(v);
    apply(v);
    document.dispatchEvent(new CustomEvent("pm-theme-choice", { detail: v }));
  }

  // For theme-pref.js: this device's own pick, and the shared default.
  window.pmTheme = {
    own: own,
    current: load,
    shared: function (v) { shared = CHOICES.indexOf(v) >= 0 ? v : null; apply(load()); }
  };

  function wire() {
    apply(load());
    document.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-theme-choice]") : null;
      if (b) choose(b.getAttribute("data-theme-choice"));
    });
    // Another tab changed the choice (or the shared default).
    window.addEventListener("storage", function (e) {
      if (e.key === KEY || e.key === PREFS_KEY || e.key === null) apply(load());
    });
  }

  apply(load());

  // The Activity rail's choice too (activity-rail.js owns it; the pref
  // "board.activity-rail"): the board's modules can arrive after the first
  // paint on a loaded machine, so a hidden rail would show for a moment.
  // Applied here from the same local copy of the prefs.
  var RAIL = "board.activity-rail", g = cachedGlobal();
  if (g && g[RAIL] === false) root.classList.add("activity-rail-hidden");

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
