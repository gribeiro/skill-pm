// PM local board: the sprint strip between the header and the needs-you strip.
// Name, status and dates of the selected sprint, its goal, a stacked progress
// bar with text labels, the `pm stats` totals and, for a closed sprint, its
// retro, then the plugins' parts (the built-in burnup plugin's graph, through
// ui.renderSprintPlugins from plugins.js). Counts come from the board's task list (so a squad board counts only
// that squad's tasks); the stats come from the /api/stats payload runs.js
// already fetched (statsPayload()), so nothing is fetched twice. Stats are
// always sprint-wide (the whole project), and labelled so.
// board.js calls renderSprint() through `ui` (app.js wires it).
import { $, ALL, LANES, NO_SPRINT, SPRINT_PREFIX, el, feature, state, ui } from "/core.js";
import { duration, statsPayload } from "/runs.js";

// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

// Bar segments, left to right; backlog (and a closed sprint's carried-over
// tasks, carriedOver()) is the unfilled rest of the track.
var SEGMENTS = ["done", "review", "in_progress", "blocked", "backlog", "carried"];
var LABEL = { carried: "carried over" };
LANES.forEach(function (l) { LABEL[l[0]] = l[1].toLowerCase(); });

// Same rounding as stats._pct: Python's round() (half to even).
export function pct(r) {
  if (r === null || r === undefined) return "—";
  var x = r * 100, f = Math.floor(x), d = x - f;
  var n = Math.abs(d - 0.5) < 1e-9 ? (f % 2 === 0 ? f : f + 1) : Math.round(x);
  return n + "%";
}

// "Nov 26" (plus the year when it isn't this year); "" when unparseable.
export function day(iso) {
  var t = Date.parse(iso);
  if (!t) return "";
  var d = new Date(t), opts = { month: "short", day: "numeric" };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return d.toLocaleDateString([], opts);
}

// Whether every count leaves the task out as a duplicate: closed as one
// (duplicate_of, done), never delivered nor in scope; a reopened duplicate
// counts again. pmtool/db.py done_duplicate() is the same rule for
// `pm stats`, milestone progress, Insights, the burn-up and the retro.
export function doneDuplicate(t) { return !!t.duplicate_of && t.status === "done"; }

// {total, done, review, in_progress, blocked, backlog} for a task list,
// without the tasks done as duplicates (doneDuplicate()).
export function countTasks(tasks) {
  tasks = tasks.filter(function (t) { return !doneDuplicate(t); });
  var c = { total: tasks.length };
  SEGMENTS.forEach(function (k) { c[k] = 0; });
  tasks.forEach(function (t) {
    var k = t.status || "backlog";
    c[k in c ? k : "backlog"]++;
  });
  return c;
}

// A closed sprint's carried-over tasks, for the count, so the strip and the
// burn-up (pmtool/burnup.py) agree. At close the unfinished tasks move on
// (retro.carried), so the board's list for a closed sprint holds only what
// was done there: the strip said "4/4 done" where the burn-up, which keeps
// carried tasks in the scope at the close, says "4 of 18". They count in
// the total (never as done) under their own key, "carried over". Only tasks
// the board has loaded count, so a squad board counts its squad's (the
// server filters /api/tasks by squad); duplicates that are done are left
// out, as the burn-up leaves them out.
export function carriedOver(sprint) {
  var r = sprint && sprint.status === "closed" && sprint.retro;
  var slugs = r && Array.isArray(r.carried) ? r.carried : [];
  if (!slugs.length) return 0;
  var want = {};
  slugs.forEach(function (s) { want[s] = true; });
  return (state.tasks || []).filter(function (t) {
    return t.project === state.project && want[t.slug] && t.sprint !== sprint.name && !doneDuplicate(t);
  }).length;
}

function selectedSprint() {
  if (state.sprint.indexOf(SPRINT_PREFIX) !== 0) return null;
  var name = state.sprint.slice(SPRINT_PREFIX.length);
  return state.sprints.filter(function (s) { return s.name === name; })[0] || null;
}

function project() {
  return state.projects.filter(function (p) { return p.name === state.project; })[0] || null;
}

// What the strip is about: {title, status, dates, goal, stats} or null.
function scope() {
  if (state.project === ALL) {
    return { title: "All projects", dates: state.projects.length + " projects",
             goal: "", stats: false };
  }
  var p = project();
  var s = selectedSprint();
  if (s) {
    var dates = s.status === "closed" ? (s.closed ? "closed " + day(s.closed) : "closed")
      : s.started ? "started " + day(s.started) : "not started";
    return { title: sprintText(s.name), status: s.status, dates: dates, goal: sprintText(s.goal),
             stats: "Sprint stats", sprint: s };
  }
  if (ui.missingSprint && ui.missingSprint()) { // a saved view picks a deleted sprint (sprint-gone.js)
    return { title: sprintText(ui.missingSprint()), status: "deleted", dates: "this saved view picks a sprint that was deleted",
             goal: "", stats: false };
  }
  if (state.sprint === NO_SPRINT && state.sprints.length) {
    return { title: "No sprint", dates: "tasks outside every sprint", goal: "", stats: false };
  }
  return { title: state.sprints.length ? "All sprints" : state.project,
           dates: state.sprints.length ? state.project + " project totals" : "project totals",
           goal: (p && p.goal) || "", stats: "Project stats" };
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

// The done/total text is shown at once, but announced (the page's one
// explicit live region, #sprint-live) only when activity changed it:
// not on load or when the user picks another project, sprint or squad (the
// first count of a scope is the baseline), at most once every LIVE_MS (a
// busy PM moves many tasks in a row), and SETTLE_MS after the change at the
// earliest. The live text is cleared after CLEAR_MS, so reading the strip
// doesn't say the count twice.
var LIVE_MS = 10000, SETTLE_MS = 1000, CLEAR_MS = 5000;
var said = null, saidAt = 0, liveTimer = null, liveNext = "", liveKey = null;

function sayDone(text) {
  var key = [state.gen, state.project, state.sprint, state.squad].join("\n");
  if (key !== liveKey) {
    liveKey = key;
    said = null;
    clearTimeout(liveTimer);
    liveTimer = null;
  }
  liveNext = text;
  if (said === null) {
    // A scope's tasks arrive after its first render (an empty list).
    if (state.ready && state.tasks.length) said = text;
    return;
  }
  if (liveTimer || text === said) return;
  liveTimer = setTimeout(flushDone, Math.max(saidAt + LIVE_MS - Date.now(), SETTLE_MS));
}

function flushDone() {
  liveTimer = null;
  if (liveNext === said) return;
  said = liveNext;
  saidAt = Date.now();
  var live = $("sprint-live");
  live.textContent = said;
  setTimeout(function () { if (live.textContent === said) live.textContent = ""; }, CLEAR_MS);
}

// tasks: the board's tasks for the sprint scope (before the needs-you
// toggle). hide: true on /squads, an unknown squad, or with no projects.
export function renderSprint(tasks, hide) {
  var strip = $("sprint-strip");
  var sc = hide ? null : scope();
  strip.hidden = !sc;
  if (!sc) return;
  var c = countTasks(tasks);
  c.carried = carriedOver(sc.sprint);
  c.total += c.carried;
  var inSquad = state.squad !== ALL;

  // On a phone the folded strip's name may not fit: it ends at a word
  // (word-fit.js, through ui), the heading keeps the whole name as its
  // accessible name.
  var name = $("sprint-name");
  if (ui.keepFitting) ui.keepFitting(name, sc.title, { named: name }); else setText(name, sc.title);
  var st = $("sprint-status");
  st.hidden = !sc.status;
  setText(st, sc.status || "");
  st.dataset.status = sc.status || "";
  setText($("sprint-dates"), sc.dates);
  var goal = $("sprint-goal");
  goal.hidden = !sc.goal;
  if (sc.goal) goal.replaceChildren(el("b", null, "Goal: "), document.createTextNode(String(sc.goal)));

  var done = c.done + "/" + c.total + " done";
  setText($("sprint-done"), done);
  sayDone(done);
  setText($("sprint-scope"), inSquad ? "in this squad" : "");

  renderBar(c);
  renderStats(sc, inSquad);
  renderRetro(sc.sprint);
  if (ui.renderSprintPlugins) ui.renderSprintPlugins(sc.sprint, inSquad);
}

// A segment's words, written inside it where they fit (020-sprint.css
// hides the name, then the figure, in a narrow segment). The bar is one
// image named by its aria-label, so these are for the eye only.
function segLabel(n, name) {
  var s = el("span", "seg-label");
  s.append(el("b", null, n), el("span", "seg-name", " " + name));
  return s;
}

var barSig = null;
function renderBar(c) {
  var bar = $("sprint-bar"), legend = $("sprint-legend");
  var segs = [], items = [];
  var sig = JSON.stringify(SEGMENTS.map(function (k) { return c[k]; }).concat([c.total]));
  SEGMENTS.forEach(function (k) {
    var n = c[k];
    // The backlog is the track's own colour, and also a segment, so its
    // count can sit in it; carried-over tasks are the rest of the track.
    if (k !== "carried" && n) {
      var s = el("span", "seg " + k);
      s.style.width = (100 * n / c.total) + "%";
      s.title = n + " " + LABEL[k];
      s.append(segLabel(n, LABEL[k]));
      segs.push(s);
    }
    if (!n && k !== "done") return;
    var li = el("li", "key " + k);
    li.append(el("span", "swatch"), el("b", null, n), document.createTextNode(" " + LABEL[k]));
    items.push(li);
  });
  // Rebuilt only when a count changed, so a poll leaves the band alone.
  if (sig === barSig && bar.childNodes.length === segs.length) return;
  barSig = sig;
  bar.replaceChildren.apply(bar, segs);
  bar.setAttribute("aria-label", c.total ? items.map(function (li) { return li.textContent; })
    .join(", ") + ", of " + c.total + " tasks" : "No tasks");
  legend.replaceChildren.apply(legend, items);
}

function stat(label, value, raw, extra) {
  var li = el("li");
  li.append(document.createTextNode(label + " "));
  var b = el("b", null, value);
  b.dataset.value = raw === null || raw === undefined ? "" : String(raw);
  li.append(b);
  if (extra) li.append(el("span", "muted", " " + extra));
  return li;
}

function renderStats(sc, inSquad) {
  var box = $("sprint-stats");
  var data = sc.stats ? statsPayload(state.project) : null;
  var t = data && data.totals;
  box.hidden = !t;
  if (!t) { box.replaceChildren(); return; }
  var list = el("ul", "sprint-stat-list");
  list.append(
    stat("avg cycle", duration(t.avg_cycle_seconds), t.avg_cycle_seconds),
    stat("success", pct(t.success_rate), t.success_rate,
         t.finished_runs ? "(" + t.ok_runs + "/" + t.finished_runs + " runs)" : "(no finished runs)"),
    stat("rework", pct(t.rework_rate), t.rework_rate,
         t.done ? "(" + t.reworked + " of " + t.done + " done)" : ""));
  if (inSquad) list.append(stat("done", t.done + "/" + t.total, t.done + "/" + t.total));
  // The facts speak for themselves (pass-2.md, copy sheet: no "Sprint
  // stats" label): the section's name is for screen readers only. On a
  // squad's board the one visible line is the news: whose tasks these are.
  box.setAttribute("aria-label", sc.stats + (inSquad ? ", whole sprint, all squads" : ""));
  if (!inSquad) { box.replaceChildren(list); return; }
  box.replaceChildren(el("h3", null, "Whole sprint, all squads"), list);
}

function renderRetro(s) {
  var box = $("sprint-retro");
  var r = s && s.status === "closed" && s.retro && Object.keys(s.retro).length ? s.retro : null;
  box.hidden = !r;
  if (!r) { box.replaceChildren(); return; }
  var n = function (v) { return Array.isArray(v) ? v.length : (v || 0); };
  var list = el("ul", "sprint-stat-list");
  list.append(
    stat("carried", String(n(r.carried)), n(r.carried),
         r.carried_to ? "to " + sprintText(r.carried_to) : ""),
    stat("blocked", String(n(r.blocked)), n(r.blocked)),
    stat("cycle", duration(r.cycle_time_avg_s), r.cycle_time_avg_s, "at close"),
    stat("rework", String(n(r.rework)), n(r.rework), n(r.rework) === 1 ? "task" : "tasks"));
  var h = el("h3", null, "Retro");
  h.id = "sprint-retro-title";
  box.setAttribute("aria-labelledby", h.id);
  box.replaceChildren(h, list);
}

// The strip sticks under the header with only its band showing while the
// lanes scroll (020-sprint.css): its sticky offset needs its own height.
function bindStick() {
  var strip = $("sprint-strip");
  if (!strip || !window.ResizeObserver) return;
  var last = -1;
  new ResizeObserver(function () {
    var h = strip.offsetHeight;
    if (h === last) return;
    last = h;
    strip.style.setProperty("--strip-h", h + "px");
  }).observe(strip);
}

feature({ name: "sprint", order: 55, bind: bindStick, ui: { renderSprint: renderSprint } });
