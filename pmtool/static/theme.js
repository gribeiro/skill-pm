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
// The theme itself (docs/design/themes.md) works the same way, on top of
// the mode: data-theme-name="<id>" on <html> (none for the default), this
// device's pick in "pm-theme-name", the shared default the pref
// "board.theme-name" (theme-name.js saves picks and lists the themes).
// From that copy it also sets the hidden Activity rail's class and Simple
// view's data-simple before the first paint (activity-rail.js and
// simple-view.js keep them in step after that).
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

  // prefs.js's local copy of the prefs ({"": global, project: its own}), or null.
  function cachedLayers() {
    try {
      var c = JSON.parse(window.localStorage.getItem(PREFS_KEY) || "null");
      return c && c.layers && typeof c.layers === "object" ? c.layers : null;
    } catch (e) { return null; }
  }

  // The global prefs from that copy, or null.
  function cachedGlobal() {
    var l = cachedLayers();
    return l && l[""] && typeof l[""] === "object" ? l[""] : null;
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

  // The theme: an id from static/themes/, or "default" (no attribute).
  var NAME_KEY = "pm-theme-name", NAME_PREF = "board.theme-name";
  var NAME_RE = /^[a-z][a-z0-9-]{1,31}$/;
  var nameMemory = null, nameShared = null;

  function validName(v) { return typeof v === "string" && NAME_RE.test(v) ? v : null; }

  function ownName() {
    try { return validName(window.localStorage.getItem(NAME_KEY)); } catch (e) { return nameMemory; }
  }

  function cachedName() {
    var g = cachedGlobal();
    return g ? validName(g[NAME_PREF]) : null;
  }

  function loadName() { return ownName() || nameShared || cachedName() || "default"; }

  function applyName(v) {
    if (!validName(v) || v === "default") root.removeAttribute("data-theme-name");
    else root.setAttribute("data-theme-name", v);
  }

  function chooseName(v) {
    v = validName(v) || "default";
    nameMemory = v;
    try { window.localStorage.setItem(NAME_KEY, v); } catch (e) { /* blocked storage: this page only */ }
    applyName(v);
    document.dispatchEvent(new CustomEvent("pm-theme-name-choice", { detail: v }));
  }

  // For theme-pref.js and theme-name.js: this device's own picks, the
  // shared defaults, and the theme switch.
  window.pmTheme = {
    own: own,
    current: load,
    shared: function (v) { shared = CHOICES.indexOf(v) >= 0 ? v : null; apply(load()); },
    ownName: ownName,
    currentName: loadName,
    sharedName: function (v) { nameShared = validName(v); applyName(loadName()); },
    chooseName: chooseName,
    applyName: applyName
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
      if (e.key === NAME_KEY || e.key === PREFS_KEY || e.key === null) applyName(loadName());
    });
  }

  apply(load());
  applyName(loadName());

  // The Activity rail's choice too (activity-rail.js owns it; the pref
  // "board.activity-rail"): the board's modules can arrive after the first
  // paint on a loaded machine, so a hidden rail would show for a moment.
  // Applied here from the same local copy of the prefs.
  var RAIL = "board.activity-rail", g = cachedGlobal();
  if (g && g[RAIL] === false) root.classList.add("activity-rail-hidden");

  // Simple view (simple-view.js owns it; the pref "board.simple", per
  // project, else the global one): data-simple before the first paint, for
  // the project the board opens on (?project=, else "board.last-project").
  // Its own scope: theme.js's names (own, load, ...) stay untouched.
  (function simpleView() {
    var SIMPLE = "board.simple", layers = cachedLayers(), p = null;
    try { p = new URLSearchParams(window.location.search).get("project"); } catch (e) { /* no URLSearchParams */ }
    if (p === null && g) p = typeof g["board.last-project"] === "string" ? g["board.last-project"] : "";
    var mine = p && layers && layers[p] && typeof layers[p] === "object" ? layers[p][SIMPLE] : undefined;
    if (typeof mine === "boolean" ? mine : !!(g && g[SIMPLE] === true)) root.setAttribute("data-simple", "");
  })();

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
