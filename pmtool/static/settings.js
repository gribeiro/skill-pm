// PM local board: the Settings page, a view of the board like Squads.
//   - /settings and /settings/<section> (route.js sets state.view to
//     "settings" and state.section), reached from the gear link in the
//     header, the command menu ("Go to Settings", one row per section) or
//     the keys G then S;
//   - a list of sections on the left (a column of links on a phone) and one
//     section at a time on the right. Sections register themselves with
//     settingsSection() from their own modules: settings-project.js
//     (Project), settings-board.js (Board, Server), settings-models.js
//     (Models);
//   - the page and the gear link are built here, so index.html is not
//     edited; while it shows, html.view-settings hides the board's own
//     parts (css/210-settings.css), whatever their modules set.
// A section's build(box) runs once, show(box) each time it is opened and
// render(box) after every board render (a poll), so a section updates in
// place without losing focus or typed text.
import { ALL, el, enc, feature, go, state } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { typing } from "/keys.js";

var SECTIONS = [];
var view = null, nav = null, body = null, gear = null;
var shown = null;        // id of the section on screen
var focusNext = false;   // move focus to the section heading after a navigation
var chordAt = 0;         // when G was pressed (G then S opens Settings)
var CHORD_MS = 1500;

// spec: {id, title, order, keywords?, build(box), show?(box), render?(box)}.
export function settingsSection(spec) {
  SECTIONS.push(spec);
  SECTIONS.sort(function (a, b) { return a.order - b.order || (a.id < b.id ? -1 : 1); });
}

// The URL of a section ("" = the first), keeping ?project=.
export function settingsUrl(id) {
  return "/settings" + (id ? "/" + id : "") + (state.project ? "?project=" + enc(state.project) : "");
}

// The project the Project section edits ("" when "All projects" is picked).
export function settingsProject() {
  if (state.project === ALL) return null;
  return state.projects.filter(function (p) { return p.name === state.project; })[0] || null;
}

// Put a fresh copy of a project (an API response) into state.projects.
export function storeProject(row) {
  state.projects = state.projects.map(function (p) {
    if (p.name !== row.name) return p;
    var out = Object.assign({}, p, row);
    delete out.changed;
    delete out.push_resumed;
    return out;
  });
}

function current() {
  for (var i = 0; i < SECTIONS.length; i++) if (SECTIONS[i].id === state.section) return SECTIONS[i];
  return SECTIONS[0] || null;
}

function gearIcon() {
  var NS = "http://www.w3.org/2000/svg";
  var svg = document.createElementNS(NS, "svg");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"]]
    .forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  [["6", "2.2", "2.36 2.36"], ["4.4", "1.5", ""], ["1.6", "1.5", ""]].forEach(function (c) {
    var n = document.createElementNS(NS, "circle");
    n.setAttribute("cx", "8"); n.setAttribute("cy", "8"); n.setAttribute("r", c[0]);
    n.setAttribute("stroke-width", c[1]);
    if (c[2]) n.setAttribute("stroke-dasharray", c[2]);
    svg.append(n);
  });
  return svg;
}

function buildGear() {
  gear = el("a", "settings-open");
  gear.id = "settings-open";
  gear.href = "/settings";
  gear.dataset.route = "";
  gear.setAttribute("aria-label", "Settings");
  gear.title = "Settings (G then S)";
  gear.append(gearIcon(), el("span", "settings-open-text", "Settings"));
  var before = document.getElementById("cmdk-open") || document.getElementById("live");
  if (before) before.before(gear);
  else document.querySelector("header.top .bar").append(gear);
}

function buildView() {
  view = el("section", "settings-view");
  view.id = "settings-view";
  view.setAttribute("aria-labelledby", "settings-title");
  view.hidden = true;
  var head = el("div", "settings-head");
  var h = el("h2", null, "Settings");
  h.id = "settings-title";
  head.append(h, el("p", "muted small", "Each change is saved as you make it."));
  nav = el("nav", "settings-nav");
  nav.setAttribute("aria-label", "Settings sections");
  var ul = el("ul");
  body = el("div", "settings-body");
  SECTIONS.forEach(function (s) {
    var li = el("li"), a = el("a", null, s.title);
    a.href = settingsUrl(s.id);
    a.dataset.route = "";
    a.dataset.section = s.id;
    li.append(a);
    ul.append(li);
    var box = el("section", "settings-section");
    box.id = "settings-" + s.id;
    box.dataset.section = s.id;
    box.setAttribute("aria-labelledby", "settings-" + s.id + "-h");
    box.hidden = true;
    var sh = el("h3", "settings-section-title", s.title);
    sh.id = "settings-" + s.id + "-h";
    sh.tabIndex = -1;
    box.append(sh);
    body.append(box);
  });
  nav.append(ul);
  var layout = el("div", "settings-layout");
  layout.append(nav, body);
  view.append(head, layout);
  document.querySelector("main .wrap").append(view);
}

function boxOf(s) { return document.getElementById("settings-" + s.id); }

export function renderSettings() {
  if (!view) return;
  var on = state.view === "settings";
  document.documentElement.classList.toggle("view-settings", on);
  view.hidden = !on;
  if (gear.getAttribute("aria-current") !== (on ? "page" : "false")) gear.setAttribute("aria-current", on ? "page" : "false");
  gear.href = settingsUrl("");
  if (!on) { shown = null; return; }
  var s = current();
  if (!s) return;
  nav.querySelectorAll("a[data-section]").forEach(function (a) {
    a.href = settingsUrl(a.dataset.section);
    var cur = a.dataset.section === s.id ? "page" : "false";
    if (a.getAttribute("aria-current") !== cur) a.setAttribute("aria-current", cur);
  });
  document.title = s.title + " · Settings · PM Local Board";
  var box = boxOf(s);
  if (shown !== s.id) {
    SECTIONS.forEach(function (x) { boxOf(x).hidden = x !== s; });
    if (!box.dataset.built) { box.dataset.built = "1"; s.build(box); }
    shown = s.id;
    if (s.show) s.show(box);
    if (focusNext) {
      focusNext = false;
      box.querySelector(".settings-section-title").focus({ preventScroll: true });
    }
  }
  if (s.render) s.render(box);
}

export function openSettings(id) {
  focusNext = true;
  go(settingsUrl(id || ""));
}

function dialogOpen() { return !!document.querySelector("dialog[open]"); }

// G then S (within CHORD_MS), when not typing and no dialog is open. In the
// capture phase, so the S doesn't also reach a card's quick-edit keys.
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (typing(e.target) || typing(document.activeElement) || dialogOpen()) { chordAt = 0; return; }
  var k = (e.key || "").toLowerCase();
  if (k === "g" && !e.shiftKey) { chordAt = Date.now(); return; }
  if (k === "s" && chordAt && Date.now() - chordAt <= CHORD_MS) {
    chordAt = 0;
    e.preventDefault();
    e.stopImmediatePropagation();
    openSettings(state.view === "settings" ? state.section : "");
    return;
  }
  if (k !== "shift") chordAt = 0;
}

export function bindSettings() {
  buildGear();
  buildView();
  // Links inside the page (section list, "see Models") move focus to the
  // section they open; app.js does the navigation itself.
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest("a[data-route]") : null;
    if (a && /^\/settings(\/|$)/.test(a.pathname)) focusNext = a !== gear || state.view !== "settings";
  }, true);
  window.addEventListener("keydown", onKey, true);
  // Before the first poll: show the page shell at once on /settings.
  if (/^\/+settings(\/|$)/.test(window.location.pathname)) document.documentElement.classList.add("view-settings");
}

registerCommand(function () {
  var out = [{ id: "go:settings", title: "Go to Settings", group: "Go to",
               keywords: "settings preferences configuration options gear", hint: "G S",
               when: function () { return state.view !== "settings"; },
               run: function () { openSettings(""); } }];
  SECTIONS.forEach(function (s) {
    out.push({ id: "settings:" + s.id, title: "Settings: " + s.title, group: "Go to",
               keywords: "settings " + (s.keywords || ""),
               when: function () { return state.view !== "settings" || shown !== s.id; },
               run: function () { openSettings(s.id); } });
  });
  return out;
});

feature({ name: "settings", order: 210, bind: bindSettings, render: renderSettings,
          ui: { renderSettings: renderSettings } });
