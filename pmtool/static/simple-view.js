// PM local board: Simple view, one switch that strips the whole board down
// (and back): cards show only the title, the priority, the sprint and the
// labels; the Activity rail, the needs-you strip, the burn-up and the other
// extras around the board, and the secondary header and filter-row
// controls are hidden. It is not a display option: board.display
// (display.js) and saved views (views.js) are left exactly as they are, and
// Simple view applies on top of whatever they show.
//   - one attribute, data-simple on <html>, which css/660-simple-view.css
//     reads: cards are built as always, and the rules hide by default and
//     list what stays, so a chip or panel another module or a plugin adds
//     later is hidden too. Hidden means display: none (out of the Tab order
//     and the accessibility tree);
//   - the pref "board.simple" (prefs.js), per project: the project's own
//     choice, else the global one (All projects sets that). theme.js sets the
//     attribute from prefs.js's local copy before the first paint;
//   - entry points: the "Simple view" button at the end of the filter row
//     (1024 px and up, and in the phone's Filters disclosure), its twin in
//     the header row (#simple-head: below 1024 px in the Filters disclosure
//     while off and in the row while on; from 1024 px only while on, on a
//     page without the filter row), the command menu's "Toggle Simple
//     view", the M key and Settings > Board's switch (settings-board.js).
import { $, ALL, el, feature, state, ui } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce, typing } from "/keys.js";
import { getPref, onPref, setPref } from "/prefs.js";

export var PREF_KEY = "board.simple";
export var ATTR = "data-simple";
export var KEY = "m";
var root = document.documentElement;
var buttons = [];
var known = false; // the projects are loaded: the pref for state.project is the one to show

// The choice for project `p` ("" = All projects): its own, else the global one.
export function simpleFor(p) {
  var own = p ? getPref(PREF_KEY, null, p) : null;
  if (typeof own === "boolean") return own;
  return getPref(PREF_KEY, false) === true;
}

export function simpleViewOn() { return root.hasAttribute(ATTR); }

function apply(on) {
  if (on === simpleViewOn()) return false;
  if (on) root.setAttribute(ATTR, "");
  else root.removeAttribute(ATTR);
  syncButtons();
  return true;
}

function syncButtons() {
  var v = simpleViewOn() ? "true" : "false";
  buttons.forEach(function (b) { if (b.getAttribute("aria-pressed") !== v) b.setAttribute("aria-pressed", v); });
}

function shown(n) { return !!n && n.isConnected && n.getClientRects().length > 0; }

// What a popover opened from `btn` anchors to and gives focus back to: the
// button itself, or, while Simple view hides it (Shift+V, V, the command
// menu's "Show requests to the PM"), the button that stands in for it
// (STAND_IN: the header's Ask the PM button for Requests, simple-ask.js),
// else the visible Simple view button; null if none shows. Display, Views
// and Requests use it.
var STAND_IN = { "requests-toggle": "ask-head" };
export function anchorFor(btn) {
  if (shown(btn)) return btn;
  if (!simpleViewOn()) return null;
  var stand = btn && STAND_IN[btn.id] ? $(STAND_IN[btn.id]) : null;
  return shown(stand) ? stand : buttons.filter(shown)[0] || null;
}

// Focus on a control Simple view just hid goes to the visible toggle.
function keepFocus() {
  var a = document.activeElement;
  if (!a || a === document.body || shown(a)) return;
  var to = buttons.filter(shown)[0];
  if (to) to.focus({ preventScroll: true });
}

export function setSimpleView(on, quiet) {
  on = !!on;
  var p = state.project || ALL;
  setPref(PREF_KEY, on, p === ALL ? undefined : p);
  var x = window.scrollX, y = window.scrollY;
  if (!apply(on)) return;
  keepFocus();
  if (window.scrollX !== x || window.scrollY !== y) window.scrollTo(x, y);
  if (!quiet) announce(on ? "Simple view on: cards show the title, priority, sprint and labels" : "Simple view off");
  if (ui.render) ui.render(); // Settings > Board's switch, the phone lane bar
}

export function toggleSimpleView() { setSimpleView(!simpleViewOn()); }

// After every render: the current project's choice (a project switch, a
// pref that arrived from the server, another tab or browser).
function follow() {
  if (!state.ready && !state.projects.length) return;
  known = true;
  if (apply(simpleFor(state.project || ALL))) keepFocus();
}

function button(id, cls) {
  var b = el("button", "toggle simple-toggle " + cls);
  b.type = "button";
  b.id = id;
  b.setAttribute("aria-pressed", simpleViewOn() ? "true" : "false");
  b.setAttribute("aria-keyshortcuts", "M");
  b.title = "Simple view: only titles, priority, sprint and labels (M)";
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  path.setAttribute("d", "M2.5 3.5h11v9h-11zM5 6.5h6M5 9.5h3.5");
  svg.append(path);
  b.append(svg, el("span", "simple-toggle-text", "Simple view"));
  b.addEventListener("click", toggleSimpleView);
  buttons.push(b);
  return b;
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (e.key !== "m" && e.key !== "M") return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  toggleSimpleView();
}

registerCommand({ id: "simple-view", title: "Toggle Simple view", group: "Display", hint: "M",
                  keywords: "simple minimal clean declutter focus plain hide",
                  run: function () { toggleSimpleView(); } });

function bindSimpleView() {
  var row = $("filter-row");
  if (row) row.append(button("simple-toggle", "simple-row"));
  var bar = document.querySelector("header.top .bar"), at = $("settings-open") || $("live");
  if (bar) {
    var head = button("simple-head", "simple-bar");
    if (at && at.parentNode === bar) bar.insertBefore(head, at);
    else bar.append(head);
  }
  document.addEventListener("keydown", onKey);
  onPref(PREF_KEY, function () { if (known) follow(); });
  follow();
}

feature({ name: "simple-view", order: 660, bind: bindSimpleView, render: follow, renderOrder: 660,
          ui: { simpleViewOn: simpleViewOn, setSimpleView: setSimpleView } });
// For Display, Views and Requests (no import, so no module cycle).
ui.anchorFor = anchorFor;
