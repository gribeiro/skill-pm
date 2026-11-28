// PM local board: "try before you pick" for the theme gallery
// (theme-gallery.js). previewTheme(id) puts a theme on the whole page for
// a moment with window.pmTheme.applyName(), which sets data-theme-name on
// <html> and saves nothing; endPreview() puts back the theme that was in
// use. A preview is never saved: only chooseTheme() (theme-name.js) saves,
// and it is called only for a pick. It ends by itself when the page leaves
// Settings > Board (a navigation, Back, another tab or window taking over),
// when the theme changes for real (a pick, another tab, another browser),
// and on pagehide, so a reload or the next page always opens in the saved
// theme.
import { feature, state } from "/core.js";
import { currentTheme, onThemeChange } from "/theme-name.js";

var previewing = null;   // the id on the page while previewing, else null
var before = null;       // the id in use before the preview
var listeners = [];

function T() { return window.pmTheme || null; }

// The theme in use (saved), whatever is previewed.
export function themeInUse() { return previewing ? before : currentTheme(); }

// The theme being previewed, or null.
export function previewed() { return previewing; }

// fn(id or null) when a preview starts, moves or ends. Returns off().
export function onPreview(fn) {
  listeners.push(fn);
  return function off() { listeners = listeners.filter(function (f) { return f !== fn; }); };
}

function tell() { listeners.slice().forEach(function (fn) { fn(previewing); }); }

export function previewTheme(id) {
  var t = T();
  if (!t || !id) return;
  if (!previewing) {
    if (id === currentTheme()) return;
    before = currentTheme();
  } else if (id === previewing) return;
  if (id === before) { endPreview(); return; }
  previewing = id;
  t.applyName(id);
  tell();
}

export function endPreview() {
  if (!previewing) return;
  var t = T(), back = before;
  previewing = null;
  before = null;
  // Only if the page still shows the preview: something else may have
  // applied a real change meanwhile (watch() below).
  if (t && currentTheme() !== back) t.applyName(back);
  tell();
}

// The page changed under the preview (theme.js re-applied a pick from
// another tab or browser): that is the theme in use now; drop the preview
// without touching the page.
function dropped() {
  if (!previewing || currentTheme() === previewing) return;
  previewing = null;
  before = null;
  tell();
}

// Off Settings > Board (or its gallery hidden): no preview.
function offGallery() {
  var g = document.querySelector(".tg-grid");
  return state.view !== "settings" || !g || !g.offsetParent;
}

function bindThemePreview() {
  onThemeChange(function () { if (previewing) dropped(); });
  if (window.MutationObserver) {
    new MutationObserver(dropped).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme-name"] });
  }
  window.addEventListener("popstate", function () { endPreview(); });
  window.addEventListener("pagehide", function () { endPreview(); });
  document.addEventListener("visibilitychange", function () { if (document.hidden) endPreview(); });
}

feature({ name: "theme-preview", order: 710, bind: bindThemePreview,
          render: function () { if (previewing && offGallery()) endPreview(); } });
