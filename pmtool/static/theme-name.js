// PM local board: the theme (docs/design/themes.md), on top of the System /
// Light / Dark mode. theme.js applies it before the first paint
// (data-theme-name on <html>, none for the default) in this order: the
// project's own pick, this device's pick, the shared default. This module
// saves each board-wide pick as the global pref "board.theme-name"
// (prefs.js) and a project's pick as that project's "board.theme-name"
// (empty: it follows the board's theme), follows both when they change
// elsewhere and when the header switches project, and lists the themes
// (GET /api/themes, one per file in static/themes/). The gallery
// (theme-gallery.js, Settings > Board) and the command menu's "Theme: ..."
// rows (theme-commands.js) build on the exports:
//   listThemes()        Promise of [{id, name, author, licence, credit,
//                       description, fonts, preview: {light, dark,
//                       style}}], the
//                       default first (fetched once per page, when the
//                       gallery or the command menu first needs it);
//   knownThemes()       those rows once they arrived, else null;
//   currentTheme()      the id in use ("default" for the default);
//   boardTheme()        the board's theme (every project without its own);
//   projectTheme(p)     project p's own theme (default: the one shown), or
//                       null (none, or one that no longer exists);
//   shownProject()      the project shown, "" under All projects;
//   chooseTheme(id, p)  apply and save a pick: for project p, else the
//                       board's (this device, and the shared default); id
//                       null with a project clears the project's pick;
//   onThemeChange(fn)   fn(id) after any change: a pick here, another tab,
//                       another browser, a project switch.
import { api } from "/api.js";
import { $, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { getPref, onPref, prefsReady, refreshPrefs, seedPref, setPref } from "/prefs.js";

export var THEME_NAME_PREF = "board.theme-name";
export var DEFAULT_THEME = "default";

var list = null;      // the promise of the listing
var known = null;     // its rows, once it arrived
var listeners = [];

function T() { return window.pmTheme || null; }

export function currentTheme() {
  var v = document.documentElement.getAttribute("data-theme-name");
  return v || DEFAULT_THEME;
}

// The page links every theme's stylesheet in <head> (board_assets.py), so
// a theme in use with its stylesheet there needs no list at start.
function linked(id) {
  return id === DEFAULT_THEME || !!document.querySelector('link[rel="stylesheet"][href="/themes/' + id + '.css"]');
}

export function knownThemes() { return known; }

function listed(id) {
  return id === DEFAULT_THEME || !known || known.some(function (r) { return r.id === id; });
}

export function boardTheme() {
  var t = T(), id = t ? t.boardName() : DEFAULT_THEME;
  return listed(id) ? id : DEFAULT_THEME;
}

export function shownProject() { return state.project || ""; }

export function projectTheme(p) {
  if (p === undefined) p = shownProject();
  if (!p) return null;
  var v = getPref(THEME_NAME_PREF, null, p);
  return typeof v === "string" && v && listed(v) ? v : null;
}

export function listThemes() {
  if (!list) {
    list = api("GET", "/api/themes").then(function (data) {
      known = (data && data.themes) || [];
      var t = T();
      if (t && t.known) t.known(known.map(function (r) { return r.id; }));
      dropUnknown();
      return known;
    }, function (err) { list = null; throw err; });
  }
  return list;
}

export function chooseTheme(id, project) {
  var t = T();
  if (!t) return;
  if (!project) { t.chooseName(id); return; }
  setPref(THEME_NAME_PREF, id || null, project);
  if (project === shownProject()) { followed = project + "\n" + (id || ""); t.project(project, id || null); }
  changed();
}

export function onThemeChange(fn) {
  listeners.push(fn);
  return function off() { listeners = listeners.filter(function (f) { return f !== fn; }); };
}

var last = null;
function changed() {
  var now = currentTheme();
  if (now === last) return;
  last = now;
  listeners.slice().forEach(function (fn) { fn(now); });
}

// A theme whose file is gone (an old pick, or a pref from a newer board):
// show the default, without saving over the pick. A project's pick that
// is gone already gave way to the board's theme (theme.js).
function dropUnknown() {
  var t = T(), id = t ? t.currentName() : DEFAULT_THEME;
  // No stylesheet for it: the list says whether it still exists (33 KB,
  // asked for at start only then; its answer calls this again).
  if (t && !known && !linked(id)) listThemes().catch(function () { /* the theme stays as applied */ });
  if (t && known && id !== DEFAULT_THEME && !listed(id)) t.applyName(DEFAULT_THEME);
  changed();
}

function nameOf(id) {
  var r = (known || []).filter(function (x) { return x.id === id; })[0];
  return r ? r.name : id;
}

// The project shown and its own pick, as theme.js last applied them: a
// poll or render that brings the same pair changes nothing.
var followed = null, followedProject = null, preloaded = null;

// Every project's own pick in one answer (GET /api/theme-names), asked for
// once when the header's project picker is pointed at, touched or focused:
// a switch to a project not shown yet then has its pick at hand (prefs.js
// caches it for the next first paint too). Not at start: it asked for each
// project's prefs there (up to 50 requests). A switch made elsewhere (the
// command menu, a link) applies the cached pick, and the server's answer
// for that project corrects it, as for any switch.
function preload() {
  if (preloaded) return;
  preloaded = api("GET", "/api/theme-names").then(function (res) {
    if (res && res.projects) seedPref(THEME_NAME_PREF, res.projects);
  }, function () { preloaded = null; /* asked again next time */ });
}

function follow() {
  var t = T();
  if (!t || (!state.ready && !state.projects.length)) return;
  var p = shownProject(), pick = p ? getPref(THEME_NAME_PREF, null, p) : null;
  pick = typeof pick === "string" ? pick : "";
  var key = p + "\n" + pick;
  if (key === followed) return;
  var switched = followedProject !== null && followedProject !== p;
  followed = key;
  followedProject = p;
  var before = currentTheme();
  t.project(p, pick || null);
  dropUnknown();
  if (!switched) return;
  // The cached pick applied at once; the server's answer corrects a stale
  // one (onPref below), then the theme shown is announced, once, by its
  // name (the list, asked for at the first switch if nothing needed it yet).
  var names = listThemes().catch(function () { /* the id stands in for the name */ });
  Promise.all([(p ? refreshPrefs(p) : Promise.resolve()).catch(function () { /* the cached pick stays */ }), names]).then(function () {
    var now = currentTheme();
    if (shownProject() === p && followedProject === p && now !== before) {
      announce("Theme: " + nameOf(now) + ", for " + (p ? "project " + p : "all projects"));
    }
  });
}

function bindThemeName() {
  var t = T();
  if (!t) return;
  last = currentTheme();
  // The project the first paint used: asking for its prefs drops a cached
  // copy of a project that is gone or was renamed (prefs.js).
  if (t.projectId && t.projectId()) getPref(THEME_NAME_PREF, null, t.projectId());
  document.addEventListener("pm-theme-name-choice", function (e) {
    setPref(THEME_NAME_PREF, e.detail);
    changed();
  });
  // Another tab: theme.js re-applies on the storage event.
  window.addEventListener("storage", function () { setTimeout(dropUnknown, 0); });
  onPref(THEME_NAME_PREF, function (v, p) {
    if (!p) { t.sharedName(v); dropUnknown(); return; }
    if (p === shownProject() || (!state.ready && p === t.projectId())) {
      followed = null;
      if (state.ready || state.projects.length) follow();
      else { t.project(p, typeof v === "string" ? v : null); dropUnknown(); }
    }
  });
  // The header's project switch: at once, before the new project's tasks
  // arrive (board.js switches state.project first; this listener is later).
  var sel = $("project");
  if (sel) sel.addEventListener("change", follow);
  // The picker (project-picker.js's combobox, or the select it stands for)
  // pointed at, touched, focused or typed in: every project's pick, once.
  ["pointerover", "pointerdown", "focusin", "keydown"].forEach(function (k) {
    document.addEventListener(k, function (e) {
      var n = e.target;
      if (!preloaded && n && (n.id === "project-combo" || n.id === "project")) preload();
    }, true);
  });
  prefsReady().then(function () {
    var mine = t.ownName(), saved = getPref(THEME_NAME_PREF, null);
    if (mine && saved === null) setPref(THEME_NAME_PREF, mine);
    else t.sharedName(saved);
    dropUnknown();
  });
  dropUnknown();
}

export { nameOf as themeName };

feature({ name: "theme-name", order: 670, bind: bindThemeName, render: follow });
