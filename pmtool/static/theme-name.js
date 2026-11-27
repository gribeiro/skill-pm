// PM local board: the theme (docs/design/themes.md), on top of the System /
// Light / Dark mode. theme.js applies it before the first paint
// (data-theme-name on <html>, none for the default) from this device's pick
// or the shared default; this module saves each pick as the global pref
// "board.theme-name" (prefs.js), follows that pref when it changes
// elsewhere, lists the themes (GET /api/themes, one per file in
// static/themes/) and adds a "Use the <name> theme" command per theme.
// The theme picker builds on the exports:
//   listThemes()        Promise of [{id, name, author, licence, credit,
//                       description, fonts, preview: {light, dark}}], the
//                       default first (fetched once per page);
//   currentTheme()      the id in use ("default" for the default);
//   chooseTheme(id)     apply and save a pick (this device, and the shared
//                       default);
//   onThemeChange(fn)   fn(id) after any change: a pick here, another tab,
//                       another browser.
import { api } from "/api.js";
import { feature } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";
import { getPref, onPref, prefsReady, setPref } from "/prefs.js";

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

export function listThemes() {
  if (!list) {
    list = api("GET", "/api/themes").then(function (data) {
      known = (data && data.themes) || [];
      dropUnknown();
      return known;
    }, function (err) { list = null; throw err; });
  }
  return list;
}

export function chooseTheme(id) {
  var t = T();
  if (t) t.chooseName(id);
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
// show the default, without saving over the pick.
function dropUnknown() {
  var t = T(), id = t ? t.currentName() : DEFAULT_THEME;
  if (t && known && id !== DEFAULT_THEME && !known.some(function (r) { return r.id === id; })) {
    t.applyName(DEFAULT_THEME);
  }
  changed();
}

function nameOf(id) {
  var r = (known || []).filter(function (x) { return x.id === id; })[0];
  return r ? r.name : id;
}

registerCommand(function () {
  if (!known) return [];
  var now = currentTheme();
  return known.map(function (r) {
    if (r.id === now) return null;
    return { id: "theme-name:" + r.id, title: "Use the " + r.name + " theme", group: "Theme",
             keywords: "theme colours colors fonts palette look " + r.id + (r.id === DEFAULT_THEME ? " default" : ""),
             run: function () { chooseTheme(r.id); announce("Using the " + r.name + " theme"); } };
  });
});

function bindThemeName() {
  var t = T();
  if (!t) return;
  last = currentTheme();
  document.addEventListener("pm-theme-name-choice", function (e) {
    setPref(THEME_NAME_PREF, e.detail);
    changed();
  });
  // Another tab: theme.js re-applies on the storage event.
  window.addEventListener("storage", function () { setTimeout(dropUnknown, 0); });
  onPref(THEME_NAME_PREF, function (v) { t.sharedName(v); dropUnknown(); });
  prefsReady().then(function () {
    var mine = t.ownName(), saved = getPref(THEME_NAME_PREF, null);
    if (mine && saved === null) setPref(THEME_NAME_PREF, mine);
    else t.sharedName(saved);
    dropUnknown();
  });
  listThemes().catch(function () { /* the list is for the commands; the theme still applies */ });
}

export { nameOf as themeName };

feature({ name: "theme-name", order: 670, bind: bindThemeName });
