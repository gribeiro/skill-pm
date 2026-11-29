// PM local board: the sprint strip's burn-up graph, the board module of the
// built-in plugin `burnup` (served as /x/burnup/burnup.js). GET
// /api/x/burnup (the `pm stats --burnup` series, worked out in
// pmtool/burnup.py) gives, per point in time, the tasks in the sprint
// (scope), those ever started and those done; this module draws it as
// inline SVG built with DOM calls.
// Fetching: once per project + sprint, then again only when a poll brings
// task or sprint events for an open sprint, or (an open sprint's x-axis
// moves on) when a step's worth of time has passed at a render. A closed
// sprint's series never changes, so it is fetched once. Nothing is redrawn
// unless the series or the open/closed choice changed, and the old graph
// stays up while a refetch is in flight, so polls don't flicker.
// The section folds to its one-line summary, and is folded until opened
// (the global pref "board.burnup-open", prefs.js: the same in every browser);
// setBurnupOpen() folds or unfolds it, from the toggle or from the "Show the
// burn-up graph" option this module adds to Settings > Board while mounted.
// mount(board) registers renderBurnup() as a board.sprintStrip() hook (run
// after each render of the sprint strip) and onEvents() as board.onEvents();
// unmounting hides the section (the plugin was disabled or is gone).
import { $, el, state } from "/core.js";
import { duration } from "/runs.js";
import { boardOption } from "/settings-board.js";
import { getPref, onPref, setPref } from "/prefs.js";

var SVG = "http://www.w3.org/2000/svg";
var W = 600, H = 100, TOP = 4; // viewBox units; the SVG stretches to fit
var PREF_KEY = "board.burnup-open";
var KINDS = /^(task_add|update|status|task_delete|board_edit|sprint_.*)$/;
// Drawn back to front; `dash` is also how the legend tells them apart.
var SERIES = [
  { key: "completed", label: "Completed", dash: "", area: true },
  { key: "scope", label: "Scope", dash: "" },
  { key: "started", label: "Started", dash: "6 4" }
];
var IDEAL = { key: "ideal", label: "Ideal", dash: "1 5" };

var board = null;     // the plugin board API, while mounted
var want = null;      // {key, project, sprint, status} the strip shows
var data = null, dataKey = null, fetchedAt = 0;
var inflight = null, again = false;
var drawn = null;     // signature of what is on screen
var failed = null;    // want.key whose first fetch failed
var open = readOpen();
var squadNote = false;

// Folded until the user opens it (pass-2.md section 7: the lanes come
// first); their choice is kept from then on.
function readOpen() { return getPref(PREF_KEY, false) === true; }

function svg(tag, attrs) {
  var n = document.createElementNS(SVG, tag);
  Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
  return n;
}

// ------------------------------------------------------------ fetching

// sprint: the strip's sprint row (null when it shows no single sprint).
// inSquad: the board is filtered to a squad (the graph is sprint-wide).
export function renderBurnup(sprint, inSquad) {
  var box = $("burnup");
  if (!sprint || !sprint.started && sprint.status !== "closed") {
    want = null;
    box.hidden = true;
    return;
  }
  var key = [state.gen, state.project, sprint.name, sprint.status].join("\n");
  if (!want || want.key !== key) {
    want = { key: key, project: state.project, sprint: sprint.name, status: sprint.status };
    load();
  } else if (sprint.status !== "closed" && data && dataKey === key &&
             Date.now() - fetchedAt > Math.max(60, data.step_seconds || 0) * 1000) {
    load();
  }
  squadNote = !!inSquad;
  box.hidden = false;
  draw();
}

// board.onEvents hook: the events of one poll. A closed sprint ignores them.
export function onEvents(events) {
  if (!want || want.status === "closed") return;
  if (events.some(function (e) { return KINDS.test(e.kind || ""); })) load();
}

function load() {
  if (inflight) { again = true; return; }
  if (!board) return;
  var w = want;
  inflight = board.api("GET", "?project=" + board.enc(w.project) + "&sprint=" + board.enc(w.sprint))
    .then(function (d) { return d; }, function () { return null; })
    .then(function (d) {
      fetchedAt = Date.now(); // a failure waits for the next event or step too
      if (!board || !want || want.key !== w.key) return;
      failed = d ? null : w.key;
      if (!d) { draw(); return; }
      data = d;
      dataKey = w.key;
      draw();
    })
    .then(function () {
      inflight = null;
      if (want && (again || want.key !== w.key)) { again = false; load(); }
      again = false;
    });
}

// ------------------------------------------------------------ drawing

function draw() {
  var ready = data && want && dataKey === want.key;
  var wait = failed === (want && want.key) ? "The graph could not be loaded." : "Loading…";
  var sig = ready ? JSON.stringify([dataKey, data.points, data.ideal, open, squadNote]) : wait;
  if (sig === drawn) return;
  drawn = sig;
  var toggle = $("burnup-toggle"), body = $("burnup-body");
  toggle.setAttribute("aria-expanded", open ? "true" : "false");
  $("burnup-summary").textContent = ready ? summary(data) : wait;
  // An empty sprint is just its summary ("No tasks yet.").
  var empty = !ready || data.points.every(function (p) { return !p.scope; });
  body.hidden = !open || empty;
  if (empty) { body.replaceChildren(); return; }
  body.replaceChildren(figure(data), legend(data), table(data));
}

export function summary(d) {
  var pts = d.points;
  if (!pts.length) return "Not started yet.";
  var a = pts[0], z = pts[pts.length - 1];
  if (!z.scope && !a.scope) return "No tasks in this sprint yet.";
  var text = z.completed + " of " + z.scope + " done, " + z.started + " started";
  if (a.scope !== z.scope) text += "; scope went from " + a.scope + " to " + z.scope;
  var secs = (Date.parse(d.end) - Date.parse(d.start)) / 1000;
  text += " (" + duration(secs) + (d.status === "closed" ? " in all)" : " so far)");
  return text + "." + (squadNote ? " Whole sprint, all squads." : "");
}

function epoch(iso) { return Date.parse(iso) / 1000; }

// Stair-step path through (x, y) pairs: a count holds until the next point.
function steps(xy) {
  var d = "M" + xy[0][0] + " " + xy[0][1];
  for (var i = 1; i < xy.length; i++) d += "H" + xy[i][0] + "V" + xy[i][1];
  return d;
}

function figure(d) {
  var t0 = epoch(d.start), span = Math.max(epoch(d.end) - t0, 1);
  var top = Math.max.apply(null, d.points.map(function (p) { return p.scope; }).concat([1]));
  var x = function (iso) { return +((epoch(iso) - t0) / span * W).toFixed(1); };
  var y = function (v) { return +(H - v / top * (H - TOP)).toFixed(1); };
  var g = svg("svg", { viewBox: "0 0 " + W + " " + H, preserveAspectRatio: "none",
                       class: "burnup-svg", role: "img", "aria-labelledby": "burnup-summary" });
  g.append(svg("path", { class: "grid", d: "M0 " + y(top) + "H" + W + "M0 " + H + "H" + W }));
  if (d.ideal) {
    g.append(svg("path", { class: "line ideal", "stroke-dasharray": IDEAL.dash,
                           d: "M" + x(d.ideal[0].t) + " " + y(0) + "L" + x(d.ideal[1].t) + " " + y(d.ideal[1].completed) }));
  }
  SERIES.forEach(function (s) {
    var xy = d.points.map(function (p) { return [x(p.t), y(p[s.key])]; });
    var line = steps(xy);
    if (s.area) g.append(svg("path", { class: "area " + s.key, d: line + "V" + H + "H" + xy[0][0] + "Z" }));
    var attrs = { class: "line " + s.key, d: line };
    if (s.dash) attrs["stroke-dasharray"] = s.dash;
    g.append(svg("path", attrs));
  });
  var fig = el("div", "burnup-figure");
  var yAxis = el("div", "burnup-y");
  yAxis.setAttribute("aria-hidden", "true");
  yAxis.append(el("span", null, top), el("span", null, "0"));
  var xAxis = el("div", "burnup-x");
  xAxis.setAttribute("aria-hidden", "true");
  xAxis.append(el("span", null, stamp(d.start, d.unit)),
               el("span", null, d.status === "closed" ? stamp(d.end, d.unit) : "now"));
  fig.append(yAxis, g, el("span"), xAxis);
  return fig;
}

// "19:24" for minute/hour steps, "Nov 26" for day steps.
function stamp(iso, unit) {
  var dt = new Date(iso);
  return unit === "day" ? dt.toLocaleDateString([], { month: "short", day: "numeric" })
    : dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function sample(s) {
  var g = svg("svg", { viewBox: "0 0 24 10", width: "24", height: "10", "aria-hidden": "true",
                       focusable: "false", class: "burnup-key" });
  if (s.area) g.append(svg("rect", { class: "area " + s.key, x: "0", y: "4", width: "24", height: "6" }));
  var attrs = { class: "line " + s.key, d: s.area ? "M0 4H24" : "M0 5H24" };
  if (s.dash) attrs["stroke-dasharray"] = s.dash;
  g.append(svg("path", attrs));
  return g;
}

function legend(d) {
  var z = d.points[d.points.length - 1];
  var list = el("ul", "burnup-legend");
  [SERIES[1], SERIES[2], SERIES[0]].forEach(function (s) {
    var li = el("li");
    li.append(sample(s), document.createTextNode(s.label + " "), el("b", null, z[s.key]));
    list.append(li);
  });
  if (d.ideal) {
    var li = el("li");
    li.append(sample(IDEAL), document.createTextNode("Ideal pace"));
    list.append(li);
  }
  return list;
}

// The points as a table for screen readers (the SVG itself is one image).
// The table sits in an .sr-only box instead of being one: a table ignores
// height: 1px, so an .sr-only table is as tall as its rows, and with one row
// per point it stretched the page into an empty band below the board.
function table(d) {
  var box = el("div", "sr-only"), t = el("table");
  box.append(t);
  t.append(el("caption", null, "Burn-up of " + d.sprint + ", " + d.unit + " steps"));
  var head = el("tr");
  ["Time", "Scope", "Started", "Completed"].forEach(function (h) { head.append(el("th", null, h)); });
  t.append(head);
  d.points.forEach(function (p) {
    var tr = el("tr");
    tr.append(el("td", null, stamp(p.t, d.unit)), el("td", null, p.scope),
              el("td", null, p.started), el("td", null, p.completed));
    t.append(tr);
  });
  return box;
}

export function burnupOpen() { return open; }

// Unfold (true) or fold the graph, and remember it for every browser
// (`fromPref`: another browser or tab did).
export function setBurnupOpen(on, fromPref) {
  on = !!on;
  if (on === open) return;
  open = on;
  if (!fromPref) setPref(PREF_KEY, open);
  drawn = null;
  if (want) draw(); // else the next strip render draws it
}

function onToggle() { setBurnupOpen(!open); }

// The fold toggle; returns a function that removes its listener.
export function bindBurnup() {
  var toggle = $("burnup-toggle");
  toggle.addEventListener("click", onToggle);
  return function () { toggle.removeEventListener("click", onToggle); };
}

// The burn-up graph: its fold toggle, the sprint strip hook and each poll's
// events. Unmounting hides the section and forgets what was shown.
export function mount(b) {
  board = b;
  open = readOpen();
  var unbind = bindBurnup();
  var unpref = onPref(PREF_KEY, function (v) { setBurnupOpen(v === true, true); });
  var unoption = boardOption({ id: "burnup", label: "Show the burn-up graph", get: burnupOpen, set: setBurnupOpen,
                               help: "Unfolds the sprint strip's burn-up graph; off shows only its one-line summary. Also its Burn-up toggle. Saved for every browser." });
  board.sprintStrip(renderBurnup);
  board.onEvents(onEvents);
  return function unmount() {
    unbind();
    unpref();
    unoption();
    board = null;
    want = data = dataKey = failed = drawn = null;
    again = false;
    $("burnup").hidden = true;
  };
}
