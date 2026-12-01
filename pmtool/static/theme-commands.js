// PM local board: the themes in the command menu (group Theme). Before
// anything is typed it offers three rows: "Theme: next" and "Theme:
// previous" (in the gallery's order, wrapping; the hint names the theme)
// and "Theme: show all themes" (Settings > Board's gallery, focus on the
// theme in use). Once something is typed, one row per theme as well,
// "Theme: <name>", so 20 or 40 themes never crowd the other commands. Each
// applies and saves the theme like a pick in the gallery: the board's
// theme, or the project's own while the project shown has one. The mode
// (System / Light / Dark) is cmdk.js's "Mode: ..." rows. The list of
// themes (GET /api/themes, 33 KB) is asked for when the menu first needs it
// (or its header button is pointed at or focused), not at start; rows that
// come while the menu is open are added to it.
// Next to them, while the board shows a project (the hint names it):
// "Theme for this project: show all themes" (the gallery, on "This
// project"), "Theme for this project: use the board's theme" while it has
// its own (clears it), and once something is typed "Theme for this
// project: <name>" per theme.
import { feature } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";
import { openSettings } from "/settings.js";
import { boardTheme, chooseTheme, knownThemes, listThemes, projectTheme, shownProject, themeName } from "/theme-name.js";
import { endPreview, themeInUse } from "/theme-preview.js";
import { focusGallery } from "/theme-gallery.js";
import { useScope } from "/theme-scope.js";

var KEYWORDS = "theme colours colors fonts palette look style";
var PROJECT_WORDS = " project this own per-project";

function use(id) {
  endPreview();
  var p = projectTheme() ? shownProject() : "";
  chooseTheme(id, p);
  announce("Using the " + themeName(id) + " theme" + (p ? " for project " + p : ""));
}

function useHere(id, p) {
  endPreview();
  chooseTheme(id, p);
  announce("Using the " + themeName(id) + " theme for project " + p);
}

function clearHere(p) {
  endPreview();
  chooseTheme(null, p);
  announce(p + " now uses the board's theme, " + themeName(boardTheme()));
}

function typed() {
  var q = document.getElementById("cmdk-q");
  return !!(q && q.value.trim());
}

// After Settings > Board shows (and its gallery has its cards).
function showAll(scope) {
  useScope(scope);
  openSettings("board");
  var tries = 0;
  (function again() {
    if (focusGallery() || ++tries > 40) return;
    setTimeout(again, 50);
  })();
}

// The rows for the project shown (`project`, its own theme `own` or null).
export function projectCommands(list, project, own, board, withEach) {
  if (!list || !list.length || !project) return [];
  var out = [{ id: "theme-project:all", title: "Theme for this project: show all themes", hint: project, group: "Theme",
               keywords: KEYWORDS + PROJECT_WORDS + " gallery choose pick browse settings",
               run: function () { showAll("project"); } }];
  if (own) {
    out.push({ id: "theme-project:clear", title: "Theme for this project: use the board's theme", hint: themeName(board),
               group: "Theme", keywords: KEYWORDS + PROJECT_WORDS + " clear reset remove board all projects default",
               run: function () { clearHere(project); } });
  }
  if (withEach) {
    list.forEach(function (r) {
      if (r.id === own) return;
      out.push({ id: "theme-project:" + r.id, title: "Theme for this project: " + r.name, hint: project, group: "Theme",
                 keywords: KEYWORDS + PROJECT_WORDS + " " + r.id, run: function () { useHere(r.id, project); } });
    });
  }
  return out;
}

export function themeCommands(list, inUse, withEach) {
  if (!list || !list.length) return [];
  var at = Math.max(0, list.map(function (r) { return r.id; }).indexOf(inUse));
  var out = [];
  if (list.length > 1) {
    var next = list[(at + 1) % list.length], prev = list[(at - 1 + list.length) % list.length];
    out.push({ id: "theme-name:next", title: "Theme: next", hint: next.name, group: "Theme",
               keywords: KEYWORDS + " next cycle switch change", run: function () { use(next.id); } });
    out.push({ id: "theme-name:previous", title: "Theme: previous", hint: prev.name, group: "Theme",
               keywords: KEYWORDS + " previous back cycle switch change", run: function () { use(prev.id); } });
  }
  out.push({ id: "theme-name:all", title: "Theme: show all themes", hint: "Settings", group: "Theme",
             keywords: KEYWORDS + " gallery choose pick browse settings", run: function () { showAll(projectTheme() ? "project" : "all"); } });
  if (withEach) {
    list.forEach(function (r) {
      if (r.id === inUse) return;
      out.push({ id: "theme-name:" + r.id, title: "Theme: " + r.name, group: "Theme",
                 keywords: KEYWORDS + " " + r.id + (r.id === "default" ? " default" : ""),
                 run: function () { use(r.id); } });
    });
  }
  return out;
}

// Ask for the list; once it is in, an open menu shows its rows (cmdk.js
// ranks again on input, as when typing).
function fetchRows() {
  if (knownThemes()) return;
  listThemes().then(function () {
    var d = document.getElementById("cmdk"), q = document.getElementById("cmdk-q");
    if (d && d.open && q) q.dispatchEvent(new Event("input"));
  }, function () { /* no list: no theme rows */ });
}

registerCommand(function () {
  var rows = knownThemes(), p = shownProject(), each = typed();
  if (!rows) { fetchRows(); return []; }
  return themeCommands(rows, themeInUse(), each).concat(projectCommands(rows, p, projectTheme(p), boardTheme(), each));
});

function bindThemeCommands() {
  var btn = document.getElementById("cmdk-open");
  if (!btn) return;
  btn.addEventListener("pointerenter", fetchRows);
  btn.addEventListener("focus", fetchRows);
}

feature({ name: "theme-commands", order: 712, bind: bindThemeCommands });
