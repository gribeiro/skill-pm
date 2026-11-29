// PM local board: milestones (the idea of Linear's project milestones), a
// goal delivered over several sprints (pmtool/milestones.py).
//   - the sprint strip shows the selected sprint's milestone as one line
//     above the goal: "Milestone Launch", "2 of 4 sprints closed", "31 of
//     58 tasks done" side by side (a --space-3 gap, meta-line.js), a slim bar with its percentage as text (not colour
//     alone), and the target date with how far off it is, an overdue one
//     said in words in a badge; the name links to Settings > Milestones;
//   - the Sprint pickers group the sprints by milestone, in this list's
//     order (sprintMilestone() in sprint-picker.js), and typing a
//     milestone's name finds its sprints;
//   - Activity sentences for the milestone_* and sprint_milestone kinds;
//   - storeAll() takes a move's answer (every milestone, in the new order).
// Data: GET /api/milestones/<project> (progress counted by the server, so
// a squad board still shows the whole milestone), again after a poll that
// brought events. The line is rebuilt only when its text changes.
import { $, SPRINT_PREFIX, api, el, enc, eventKind, eventKindSpec, feature, state } from "/core.js";
import { metaGap } from "/meta-line.js";
import { pickers, sprintMilestone } from "/sprint-picker.js";

var rows = [], loadedFor = null, loadSeq = 0, reloadTimer = null;
var line = null, lineSig = "";
var listeners = [];

// ------------------------------------------------------------ data

export function milestones() { return rows; }

// Call fn() after each load (settings-milestones.js redraws its list).
export function onMilestones(fn) { listeners.push(fn); }

export function load() {
  var project = state.project, seq = ++loadSeq;
  if (!project) { rows = []; loadedFor = null; changed(); return Promise.resolve(); }
  loadedFor = project;
  return api("GET", "/api/milestones/" + enc(project)).then(function (data) {
    if (seq !== loadSeq || project !== state.project) return;
    rows = (data && data.milestones) || [];
    changed();
  }).catch(function () { /* keep what we had; the next event retries */ });
}

// The server's list order (pmtool/milestones.py list_milestones): open
// ones first, then by position, then id.
export function listOrder(a, b) {
  return ((a.status === "closed") - (b.status === "closed")) || ((a.position || 0) - (b.position || 0)) || (a.id - b.id);
}

// A write's response (one milestone with its progress) in place of its row,
// and in its place in the list at once: a close or reopen moves it between
// the open and closed ones without waiting for the next load.
export function store(m) {
  if (!m || m.project !== state.project) return;
  var at = rows.findIndex(function (r) { return r.id === m.id; });
  if (at >= 0) rows[at] = m; else rows.push(m);
  rows.sort(listOrder);
  changed();
}

// A write's response that lists every milestone (a move) in place of them.
export function storeAll(project, list) {
  if (project !== state.project || !Array.isArray(list)) return;
  rows = list;
  changed();
}

function changed() {
  paint();
  Object.keys(pickers).forEach(function (k) { pickers[k].refresh(); });
  listeners.forEach(function (fn) { fn(); });
}

// The milestone sprint `name` of this project is in, or null.
export function milestoneOfSprint(name) {
  for (var i = 0; i < rows.length; i++) {
    var sp = rows[i].sprints || [];
    for (var j = 0; j < sp.length; j++) if (sp[j].name === name) return rows[i];
  }
  return null;
}

sprintMilestone(function (name) {
  var m = milestoneOfSprint(name);
  return m ? { name: m.name, rank: rows.indexOf(m), closed: m.status === "closed" } : null;
});

// ------------------------------------------------------------ words

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

// "53%" of the tasks done, or "" with no tasks.
export function percent(m) {
  var t = m.tasks || {};
  return t.total ? Math.round(100 * t.done / t.total) + "%" : "";
}

// "Dec 15" (plus the year when it isn't this year), from "YYYY-MM-DD".
export function dayText(iso) {
  var p = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  if (!p) return "";
  var d = new Date(Number(p[1]), Number(p[2]) - 1, Number(p[3])), o = { month: "short", day: "numeric" };
  if (d.getFullYear() !== new Date().getFullYear()) o.year = "numeric";
  return d.toLocaleDateString([], o);
}

// The target in words: {text, overdue} or null without a target.
//   "Target Dec 15, in 18 days" / "Target Dec 15, today" /
//   "Overdue: target was Nov 20, 7 days ago" / "Target Dec 15" (closed)
export function targetWords(m) {
  if (!m.target) return null;
  var day = dayText(m.target), n = m.days_left;
  if (m.status === "closed" || n === null || n === undefined) return { text: "Target " + day, overdue: false };
  if (n < 0) return { text: "Overdue: target was " + day + ", " + plural(-n, "day", "days") + " ago", overdue: true };
  if (n === 0) return { text: "Target " + day + ", today", overdue: false };
  return { text: "Target " + day + ", in " + plural(n, "day", "days"), overdue: false };
}

// ["2 of 4 sprints closed", "31 of 58 tasks done"].
export function progressParts(m) {
  var sc = m.sprint_counts || { closed: 0, total: 0 }, t = m.tasks || { done: 0, total: 0 };
  return [sc.closed + " of " + plural(sc.total, "sprint", "sprints") + " closed",
          t.done + " of " + plural(t.total, "task", "tasks") + " done"];
}

// "2 of 4 sprints closed, 31 of 58 tasks done".
export function progressText(m) { return progressParts(m).join(", "); }

// The slim bar: a progressbar with its value as text beside it.
export function bar(m, cls) {
  var t = m.tasks || { done: 0, total: 0 }, pc = t.total ? Math.round(100 * t.done / t.total) : 0;
  var b = el("span", "ms-bar" + (cls ? " " + cls : ""));
  b.setAttribute("role", "progressbar");
  b.setAttribute("aria-valuemin", "0");
  b.setAttribute("aria-valuemax", "100");
  b.setAttribute("aria-valuenow", String(pc));
  b.setAttribute("aria-valuetext", t.total ? t.done + " of " + t.total + " tasks done, " + pc + "%" : "No tasks yet");
  b.setAttribute("aria-label", "Milestone " + m.name + " progress");
  var fill = el("span", "ms-fill");
  fill.style.width = pc + "%";
  b.append(fill);
  return b;
}

// ------------------------------------------------------------ the strip line

// The gap between two facts (meta-line.js; read aloud as ", ").
function sep() { return metaGap(); }

function selectedName() {
  if (!state.project || state.sprint.indexOf(SPRINT_PREFIX) !== 0) return null;
  return state.sprint.slice(SPRINT_PREFIX.length);
}

function place() {
  var goal = $("sprint-goal");
  if (goal && line.nextElementSibling !== goal) goal.before(line);
}

function paint() {
  if (!line) return;
  place();
  var name = selectedName(), m = name ? milestoneOfSprint(name) : null;
  line.hidden = !m;
  if (!m) { lineSig = ""; return; }
  var tw = targetWords(m), pc = percent(m);
  var sig = JSON.stringify([m.id, m.name, m.status, progressText(m), pc, tw, state.project]);
  if (sig === lineSig) return;
  lineSig = sig;
  var link = el("a", "ms-name", m.name);
  link.href = "/settings/milestones?project=" + enc(state.project);
  link.dataset.route = "";
  link.title = m.goal ? "Goal: " + m.goal : "Milestones in Settings";
  var parts = [el("span", "ms-word", "Milestone"), " ", link];
  if (m.status === "closed") parts.push(" ", el("span", "ms-badge", "Closed"));
  var pp = progressParts(m); // each part stays on one line
  parts.push(sep(), el("span", "ms-count", pp[0]),
             sep(), el("span", "ms-count", pp[1]));
  var meter = el("span", "ms-meter");
  meter.append(bar(m), el("span", "ms-pct", pc || "no tasks"));
  parts.push(sep(), meter);
  if (tw) {
    parts.push(sep());
    parts.push(el("span", tw.overdue ? "ms-badge ms-overdue" : "ms-target", tw.text));
  }
  line.replaceChildren.apply(line, parts);
}

// ------------------------------------------------------------ hooks

eventKind("milestone_add", { board: false, sentence: function (d) {
  return ["Added milestone " + (d.milestone || "") + (d.target ? ", target " + dayText(d.target) : "")];
} });
eventKind("milestone_update", { board: false, sentence: function (d) {
  var ch = d.changed || [];
  if (ch.indexOf("name") >= 0 && d.from) return ["Renamed milestone " + d.from + " to " + d.milestone];
  if (ch.length === 1 && ch[0] === "target") {
    return [d.target ? "Set the target of milestone " + d.milestone + " to " + dayText(d.target)
                     : "Cleared the target of milestone " + d.milestone];
  }
  return ["Changed the " + (ch.join(" and ") || "details") + " of milestone " + d.milestone];
} });
eventKind("milestone_close", { board: false, sentence: function (d) {
  var n = (d.open_sprints || []).length;
  return ["Closed milestone " + d.milestone + (n ? " with " + plural(n, "sprint", "sprints") + " still open" : "")];
} });
eventKind("milestone_reopen", { board: false, sentence: function (d) { return ["Reopened milestone " + d.milestone]; } });
eventKind("milestone_remove", { board: false, sentence: function (d) {
  var n = (d.sprints || []).length;
  return ["Removed milestone " + d.milestone + (n ? "; its " + plural(n, "sprint", "sprints") + " stay, in no milestone" : "")];
} });
eventKind("milestone_move", { board: false, sentence: function (d) {
  var where = d.before ? "before " + d.before : d.after ? "after " + d.after : d.top ? "to the top" : "to the bottom";
  return ["Moved milestone " + d.milestone + " " + where];
} });
eventKind("sprint_milestone", { board: false, sentence: function (d) {
  if (!d.milestone) return ["Took " + d.sprint + " out of milestone " + (d.from || "")];
  return [(d.from ? "Moved " + d.sprint + " from milestone " + d.from + " to " : "Put " + d.sprint + " in milestone ") + d.milestone];
} });

// Any event that isn't settings noise can change a milestone's progress (a
// task done, a sprint closed): reload once the batch settles.
function onEvents(events) {
  if (!events.some(function (e) { var s = eventKindSpec(e.kind); return !(s && s.quiet); })) return;
  clearTimeout(reloadTimer);
  reloadTimer = setTimeout(load, 250);
}

function render() {
  if (!line) return;
  if (state.ready && loadedFor !== (state.project || null)) load();
  else paint();
}

function bind() {
  line = el("p", "sprint-milestone");
  line.id = "sprint-milestone";
  line.hidden = true;
  // A day boundary changes "in N days": reload now and then.
  setInterval(function () { if (!document.hidden && state.project) load(); }, 3600000);
}

feature({ name: "milestones", order: 550, bind: bind, onEvents: onEvents, render: render });
