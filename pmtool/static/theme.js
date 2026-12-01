// PM local board: the System / Light / Dark mode switch. A classic script
// loaded in <head> before app.css, so the saved choice is on <html> before
// the first paint (no flash of the other mode). data-theme="light"|"dark"
// pins the mode (app.css sets color-scheme from it and every token is a
// light-dark() pair); no attribute means follow the OS.
// The mode is per device: a pick here is kept in this browser's
// localStorage ("pm-theme"; for this page only when storage is blocked).
// theme-pref.js also saves each pick as the pref "board.theme", which a
// browser that has no pick of its own follows: before the first paint from
// prefs.js's local copy ("pm-prefs"), later through window.pmTheme.
// The theme itself (docs/design/themes.md) works the same way, on top of
// the mode: data-theme-name="<id>" on <html> (none for the default), this
// device's pick in "pm-theme-name", the shared default the pref
// "board.theme-name" (theme-name.js saves picks and lists the themes).
// A project can have its own theme: "board.theme-name" in that project's
// prefs layer. It wins while the board shows that project, so the order
// is the project's pick, this device's pick, the shared default. Before
// the first paint it is read from prefs.js's copy, for the project the
// board opens on (?project=, else "board.last-project"; none under All
// projects); theme-name.js follows project switches with project().
// From that copy it also sets the hidden Activity rail's class and Simple
// view's data-simple before the first paint (activity-rail.js and
// simple-view.js keep them in step after that).
// Also, first of all: on Back/Forward the browser may run its stored copies
// of the board's files unasked while the page itself is new
// (pmtool/static_cache.py). The page's <meta name="pm-static"> changes with
// the files; a Back/Forward load whose mark is not the one this tab loaded
// last stops the page before any module runs and reloads it (a reload asks
// the server for every file), so old modules never run beside a new page.
(function () {
  "use strict";
  var MARK_KEY = "pm-static-mark";
  var meta = document.querySelector('meta[name="pm-static"]');
  if (!meta) return;
  var mark = meta.getAttribute("content"), last = null;
  try {
    last = window.sessionStorage.getItem(MARK_KEY);
    window.sessionStorage.setItem(MARK_KEY, mark);
  } catch (e) { last = null; } // storage blocked: reload on every Back
  var nav = window.performance && performance.getEntriesByType &&
    performance.getEntriesByType("navigation")[0];
  if (nav && nav.type === "back_forward" && last !== mark) {
    window.stop();
    window.location.reload();
  }
})();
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
  var proj = "", projName = null;   // the project shown, and its own pick
  var knownIds = null;              // the listed themes, once known

  function validName(v) { return typeof v === "string" && NAME_RE.test(v) ? v : null; }

  function ownName() {
    try { return validName(window.localStorage.getItem(NAME_KEY)); } catch (e) { return nameMemory; }
  }

  function cachedName() {
    var g = cachedGlobal();
    return g ? validName(g[NAME_PREF]) : null;
  }

  // The board's theme: what every project without its own pick shows.
  function boardName() { return ownName() || nameShared || cachedName() || "default"; }

  // A project's pick counts while its theme exists: a removed or unknown id
  // falls back to the board's theme (the list: the theme links in <head>,
  // or theme-name.js's GET /api/themes; before either, any valid id).
  function listed(v) { return v === "default" || !knownIds || knownIds.indexOf(v) >= 0; }
  function projectPick() { var v = validName(projName); return v && listed(v) ? v : null; }

  function loadName() { return projectPick() || boardName(); }

  function applyName(v) {
    var now = root.getAttribute("data-theme-name");
    if (!validName(v) || v === "default") { if (now !== null) root.removeAttribute("data-theme-name"); }
    else if (now !== v) root.setAttribute("data-theme-name", v);
  }

  function chooseName(v) {
    v = validName(v) || "default";
    nameMemory = v;
    try { window.localStorage.setItem(NAME_KEY, v); } catch (e) { /* blocked storage: this page only */ }
    applyName(loadName());
    document.dispatchEvent(new CustomEvent("pm-theme-name-choice", { detail: v }));
  }

  // The project shown ("" for none) and its own pick (null: none).
  function project(p, v) {
    proj = typeof p === "string" ? p : "";
    projName = proj ? validName(v) : null;
    applyName(loadName());
  }

  function knownFromLinks() {
    var links = document.querySelectorAll('link[rel="stylesheet"][href^="/themes/"]'), ids = [];
    for (var i = 0; i < links.length; i++) {
      var m = /^\/themes\/([a-z][a-z0-9-]{1,31})\.css$/.exec(links[i].getAttribute("href"));
      if (m) ids.push(m[1]);
    }
    return ids.length ? ids : null;
  }

  // For theme-pref.js and theme-name.js: this device's own picks, the
  // shared defaults, and the mode switch.
  window.pmTheme = {
    own: own,
    current: load,
    shared: function (v) { shared = CHOICES.indexOf(v) >= 0 ? v : null; apply(load()); },
    ownName: ownName,
    currentName: loadName,
    sharedName: function (v) { nameShared = validName(v); applyName(loadName()); },
    chooseName: chooseName,
    applyName: applyName,
    boardName: boardName,
    project: project,
    projectId: function () { return proj; },
    projectName: projectPick,
    known: function (ids) { knownIds = ids && ids.length ? ids.slice() : null; applyName(loadName()); }
  };

  function wire() {
    apply(load());
    if (!knownIds) knownIds = knownFromLinks();
    applyName(loadName());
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

  // The project the board opens on (?project=, else "board.last-project";
  // "" is All projects) and its own theme, from prefs.js's copy.
  (function firstProject() {
    var g = cachedGlobal(), layers = cachedLayers(), p = null;
    try { p = new URLSearchParams(window.location.search).get("project"); } catch (e) { /* no URLSearchParams */ }
    if (p === null) p = g && typeof g["board.last-project"] === "string" ? g["board.last-project"] : "";
    proj = p || "";
    var own = proj && layers && layers[proj] && typeof layers[proj] === "object" ? layers[proj][NAME_PREF] : null;
    projName = validName(own);
  })();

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
