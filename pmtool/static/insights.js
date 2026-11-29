// PM local board: the Insights page (/insights): how the work is going over
// closed sprints, from GET /api/insights (pmtool/insights.py, the same
// numbers as `pm stats --by X --json`). This module:
//   - registers the page (pageRoute) and its ways in: an "Insights" link
//     last in the header's views (after the plugins' links; it follows the
//     rule for view links, nav-room.js, and gives way first),
//     "Compare sprints in Insights" under the sprint strip's stats,
//     G then N, and a "Go to Insights" command-menu entry;
//   - picks the sprints: the last 3, the last 6 or all closed sprints (closed
//     ones whatever the board's Show closed choice: an open sprint's numbers
//     are still moving); the range and the Breakdown's grouping are the
//     global pref board.insights ({range, by}, prefs.js), so they are kept
//     across reloads and follow you to another browser;
//   - loads once per project and range, and again only when a poll brings a
//     sprint_close event (no polling of its own); polls re-render nothing
//     unless the data changed, so focus and open tables survive them;
//   - under "All projects" asks for one project (sprints are per project).
// insights-view.js builds the panels, insights-charts.js draws them.
// While the page shows, html.view-insights hides the board's own parts
// (css/540-insights.css).
import { $, ALL, api, el, enc, feature, go, routeUrl, state } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { goKey } from "/go-keys.js";
import { announce } from "/keys.js";
import { hideTip } from "/insights-charts.js";
import { GROUPS, breakdownPanel, kpis, panels } from "/insights-view.js";
import { getPref, onPref, setPref } from "/prefs.js";

pageRoute("insights", "/insights");

var RANGES = [["3", "Last 3"], ["6", "Last 6"], ["all", "All"]];
var view, head, sub, rangeBar, kpiBox, grid, status, notes, link, factsLink, phoneLink;
var data = null, dataKey = null, inflight = null, failed = null;
var wasOn = false, drawn = null, observer = null;
// The range and grouping last picked (the pref board.insights).
var PREF = "board.insights";
function fromPref(v) {
  v = v && typeof v === "object" ? v : {};
  var range = RANGES.some(function (r) { return r[0] === v.range; }) ? v.range : "all";
  var by = GROUPS.some(function (g) { return g[0] === v.by; }) ? v.by : "label";
  return { range: range, by: by };
}
var prefs = fromPref(getPref(PREF, null));
function savePrefs() { setPref(PREF, { range: prefs.range, by: prefs.by }); }

// ------------------------------------------------------------ the page frame

function build() {
  view = el("section", "insights-view page");
  view.id = "insights-view";
  view.setAttribute("aria-labelledby", "insights-title");
  view.hidden = true;
  head = el("div", "ins-head page-head");
  var titles = el("div", "ins-titles page-head-titles"), h = el("h2", null, "Insights");
  h.id = "insights-title";
  h.tabIndex = -1;
  sub = el("p", "ins-sub page-head-sub");
  titles.append(h, sub);
  rangeBar = el("div", "segmented ins-range");
  rangeBar.setAttribute("role", "group");
  rangeBar.setAttribute("aria-label", "Closed sprints");
  RANGES.forEach(function (r) {
    var b = el("button", null, r[1]);
    b.type = "button";
    b.dataset.range = r[0];
    b.setAttribute("aria-pressed", String(r[0] === prefs.range));
    b.addEventListener("click", function () { setRange(r[0]); });
    rangeBar.append(b);
  });
  var acts = el("div", "page-head-acts");
  acts.append(rangeBar);
  head.append(titles, acts);
  status = el("p", "ins-status");
  status.setAttribute("role", "status");
  kpiBox = el("div", "ins-kpi-box");
  grid = el("div", "ins-grid");
  notes = el("ul", "ins-notes muted small");
  view.append(head, status, kpiBox, grid, notes);
  document.querySelector("main .wrap").append(view);
  if (window.ResizeObserver) observer = new ResizeObserver(function () { drawCharts(); });

  link = el("a", null, "Insights");
  link.href = "/insights";
  link.id = "nav-insights";
  link.dataset.route = "";
  link.title = "Insights (G then N)";
  // The header's rule for view links (nav-room.js); "end": it stays last in
  // the views (plugin-pages.js adds links before it), so when it gives way
  // no other link moves.
  link.dataset.navFit = "end";
  link.setAttribute("aria-current", "false");
  var nav = document.querySelector("header.top nav.views");
  if (nav) nav.append(link);
  // On a phone, a row of the Filters disclosure (with Inbox and Settings).
  phoneLink = el("a", "insights-open");
  phoneLink.id = "insights-open";
  phoneLink.href = "/insights";
  phoneLink.dataset.route = "";
  phoneLink.append(chartIcon(), el("span", null, "Insights"));
  var gear = $("settings-open"), bar = document.querySelector("header.top .bar");
  if (gear) gear.before(phoneLink); else if (bar) bar.append(phoneLink);
  // The sprint strip's stats always lead here too (also where the header's
  // link gives way).
  factsLink = el("a", "ins-facts-link", "Compare sprints in Insights");
  factsLink.href = "/insights";
  factsLink.dataset.route = "";
  var facts = document.querySelector("#sprint-strip .sprint-facts");
  if (facts) facts.append(factsLink);
}

// Three bars on a baseline, in the header icons' style (16 px, 1.5 px strokes).
function chartIcon() {
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"],
   ["class", "header-icon"]].forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  var p = document.createElementNS(NS, "path");
  p.setAttribute("d", "M2 14h12M4 11.5v-3M8 11.5v-8M12 11.5v-5");
  svg.append(p);
  return svg;
}

function setRange(r, saved) {
  if (r === prefs.range) return;
  prefs.range = r;
  if (!saved) savePrefs();
  Array.prototype.forEach.call(rangeBar.children, function (b) { b.setAttribute("aria-pressed", String(b.dataset.range === r)); });
  if (state.view === "insights") load();
}

function setBy(by) {
  if (by === prefs.by || !data) return;
  prefs.by = by;
  savePrefs();
  var old = grid.querySelector('[data-chart="breakdown"]');
  var fresh = breakdownPanel(data, by, setBy);
  old.replaceWith(fresh);
  var b = fresh.querySelector('[data-by="' + by + '"]');
  if (b) b.focus();
  announce("Breakdown by " + by);
}

// ------------------------------------------------------------ loading

function key() { return state.project + "\n" + prefs.range; }

function load() {
  if (state.project === ALL || !state.project) return;
  var k = key();
  if (inflight === k) return;
  inflight = k;
  failed = null;
  paint();
  api("GET", "/api/insights?project=" + enc(state.project) + "&range=" + enc(prefs.range)).then(function (d) {
    if (inflight !== k) return;
    inflight = null;
    data = d;
    dataKey = k;
    paint();
  }, function (err) {
    if (inflight !== k) return;
    inflight = null;
    failed = err.message || "error";
    paint();
  });
}

// ------------------------------------------------------------ painting

function drawCharts() {
  if (!view || view.hidden) return;
  hideTip();
  Array.prototype.forEach.call(grid.children, function (p) { if (p._draw) p._draw(); });
}

function scopeText(d) {
  var names = d.scope.sprints;
  if (!names.length) return "No closed sprints yet";
  var what = prefs.range === "all" ? "All " + names.length + " closed sprint" + (names.length === 1 ? "" : "s")
    : "The last " + names.length + " closed sprint" + (names.length === 1 ? "" : "s");
  return what + (names.length > 1 ? ": " + names[0] + " to " + names[names.length - 1] : ": " + names[0]);
}

function paint() {
  if (!view || state.view !== "insights") return;
  if (state.project === ALL || !state.project) {
    if (drawn === "all") return;
    drawn = "all";
    sub.textContent = "";
    rangeBar.hidden = true;
    status.textContent = "Insights compare one project's sprints. Pick a project in the header to see them.";
    kpiBox.replaceChildren();
    grid.replaceChildren();
    notes.replaceChildren();
    return;
  }
  rangeBar.hidden = false;
  var ready = data && dataKey === key();
  if (!ready) {
    status.textContent = failed ? "Couldn't load insights: " + failed : "Loading…";
    if (!data || data.project !== state.project) {
      drawn = null;
      sub.textContent = "";
      kpiBox.replaceChildren();
      grid.replaceChildren();
    }
    return;
  }
  if (drawn === dataKey + JSON.stringify(data)) return;
  drawn = dataKey + JSON.stringify(data);
  sub.textContent = scopeText(data);
  status.textContent = data.sprints.length ? "" : "No closed sprints yet: Insights fill in once a sprint is closed.";
  kpiBox.replaceChildren(data.sprints.length ? kpis(data) : "");
  var focusedChart = document.activeElement && document.activeElement.closest &&
    document.activeElement.closest(".ins-panel") ? document.activeElement.closest(".ins-panel").dataset.chart : null;
  grid.replaceChildren.apply(grid, data.sprints.length ? panels(data, prefs.by, setBy) : []);
  notes.replaceChildren.apply(notes, (data.sprints.length ? data.notes : []).map(function (n) { return el("li", null, n); }));
  if (observer) { observer.disconnect(); observer.observe(grid); }
  drawCharts();
  if (focusedChart) {
    var again = grid.querySelector('[data-chart="' + focusedChart + '"] .ins-title');
    if (again) { again.tabIndex = -1; again.focus({ preventScroll: true }); }
  }
}

function render() {
  if (!view) return;
  var on = state.view === "insights";
  document.documentElement.classList.toggle("view-insights", on);
  view.hidden = !on;
  var cur = on ? "page" : "false";
  if (link) {
    [link, phoneLink].forEach(function (a) { if (a.getAttribute("aria-current") !== cur) a.setAttribute("aria-current", cur); });
    var href = routeUrl("insights");
    [link, factsLink, phoneLink].forEach(function (a) { if (a.getAttribute("href") !== href) a.setAttribute("href", href); });
  }
  if (on && !wasOn) {
    drawn = null;
    view.querySelector("#insights-title").focus({ preventScroll: true });
  }
  if (!on && wasOn) hideTip();
  wasOn = on;
  if (!on) return;
  document.title = "Insights · ServicePM";
  if (state.project !== ALL && key() !== dataKey && inflight !== key()) load();
  paint();
}

// A closed sprint is the only thing that changes what the page shows.
function onEvents(events) {
  if (!events.some(function (e) { return e.kind === "sprint_close"; })) return;
  dataKey = null; // stale: the next render (or now, if showing) refetches
  if (state.view === "insights") load();
}

export function openInsights() {
  if (state.view === "insights") { var h = $("insights-title"); if (h) h.focus(); return; }
  go(routeUrl("insights"));
}

goKey("n", "Insights", openInsights);

// Picked in another tab or browser: follow it (focus stays where it is).
onPref(PREF, function (v) {
  var next = fromPref(v);
  if (next.by !== prefs.by) { prefs.by = next.by; drawn = null; }
  if (next.range !== prefs.range && rangeBar) setRange(next.range, true);
  else if (state.view === "insights" && view) paint();
});

registerCommand({ id: "go:insights", title: "Go to Insights", group: "Go to", hint: "G N",
  keywords: "insights stats charts cycle time rework throughput models cost analytics",
  when: function () { return state.ready && state.projects.length > 0 && state.view !== "insights"; },
  run: function () { openInsights(); } });

feature({ name: "insights", order: 540, bind: build, render: render, onEvents: onEvents });
