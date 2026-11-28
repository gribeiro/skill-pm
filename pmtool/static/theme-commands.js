// PM local board: the themes in the command menu (group Theme). Before
// anything is typed it offers three rows: "Theme: next" and "Theme:
// previous" (in the gallery's order, wrapping; the hint names the theme)
// and "Theme: show all themes" (Settings > Board's gallery, focus on the
// theme in use). Once something is typed, one row per theme as well,
// "Theme: <name>", so 20 or 40 themes never crowd the other commands. Each
// applies and saves the theme like a pick in the gallery. The mode (System
// / Light / Dark) is cmdk.js's "Mode: ..." rows.
import { feature } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";
import { openSettings } from "/settings.js";
import { chooseTheme, listThemes, themeName } from "/theme-name.js";
import { endPreview, themeInUse } from "/theme-preview.js";
import { focusGallery } from "/theme-gallery.js";

var rows = null;
var KEYWORDS = "theme colours colors fonts palette look style";

function use(id) {
  endPreview();
  chooseTheme(id);
  announce("Using the " + themeName(id) + " theme");
}

function typed() {
  var q = document.getElementById("cmdk-q");
  return !!(q && q.value.trim());
}

// After Settings > Board shows (and its gallery has its cards).
function showAll() {
  openSettings("board");
  var tries = 0;
  (function again() {
    if (focusGallery() || ++tries > 40) return;
    setTimeout(again, 50);
  })();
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
             keywords: KEYWORDS + " gallery choose pick browse settings", run: showAll });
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

registerCommand(function () { return themeCommands(rows, themeInUse(), typed()); });

function bindThemeCommands() {
  listThemes().then(function (list) { rows = list; }, function () { /* no list: no theme rows */ });
}

feature({ name: "theme-commands", order: 712, bind: bindThemeCommands });
