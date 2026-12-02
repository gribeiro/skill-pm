// PM local board: pieces of the Roadmap's rows (roadmap-list.js): the
// planned group, built from the board's own sprints (state.sprints, in
// their order: the active one, then the planned ones) with the roadmap goal
// each came from, and the small parts every row shares. A planned row is
// settled (it moves with its sprint: roadmap-move-rows.js): its sprint, its tasks and "Open on the board"
// (request-goal.js's button). Its task count is the item's `task_count` (or
// its `tasks`: roadmap-handoff, a list or a number) when the API gives it,
// else the board's tasks in that sprint; either way without the tasks done
// as duplicates, as the sprint strip counts (sprint.js countTasks()). The row
// shows done/total ("2/5 tasks done"): the item's `progress` (one goal per
// sprint, so the sprint's tasks and the ones filed for the goal, each once;
// pmtool/roadmap_one_goal.py), and a goal that shares its sprint with
// another (planned before that rule) says so and counts only the tasks
// filed for it. In the "Waiting for the PM to plan" group each goal
// says whether the PM has seen it (pmLine: pm_ack, pm_waiting), and the
// group says, with the request wait lines (request-wait.js, in the goals'
// wording), how long the oldest unseen goal has waited, when the PM last
// checked and whether a PM session runs (docs/roadmap.md, section 14).
import { api, el, enc, state } from "/core.js";
import { sprintButton } from "/request-goal.js";
import { since, waitLines } from "/request-wait.js";
import { sprintLabel, sprintText } from "/sprint-label.js";
import { who } from "/roadmap-data.js";
import { fillMeta } from "/meta-line.js";
import { countTasks } from "/sprint.js";

export function plural(n, w) { return n + " " + w + (n === 1 ? "" : "s"); }
export function tone(n, t) { n.dataset.tone = t; return n; }
export function text(cls, t) { return t ? el("p", cls, t) : ""; }

export function btn(cls, label, name, fn) {
  var b = el("button", cls, label);
  b.type = "button";
  if (name) b.setAttribute("aria-label", name);
  b.addEventListener("click", fn);
  return b;
}

// The stop on the line: the goal's place in the sequence.
export function node(n) {
  var s = el("span", "rm-node", String(n));
  s.setAttribute("aria-hidden", "true");
  return s;
}

export function whyLine(t) {
  var p = el("p", "rm-why");
  p.append(el("span", "rm-why-label", "Why: "), t);
  return p;
}

// The last line of a card: facts side by side (a .meta-line), who proposed
// it (and edited it) unless `settled`, then the card's buttons.
export function foot(it, extra, acts, settled) {
  var bits = (extra || []).slice(), f = el("div", "rm-foot"), line = el("p", "rm-meta meta-line");
  if (it && !settled) {
    bits.push("Proposed by " + who(it.proposed_by, true));
    if (it.edited_by && it.edited_by !== it.proposed_by) bits.push("edited by " + who(it.edited_by, true));
  }
  fillMeta(line, bits);
  f.append(line, acts);
  return f;
}

// Has the PM seen this approved goal? "Seen by the PM: <its note>" (it ran
// pm roadmap ack, or planned it), "Seen by the PM, not planned yet" (the
// acknowledgement went stale: it is woken again), or "Not seen by the PM
// yet"; then when. The times tick with the wait lines (every 30 s).
export function pmLine(it) {
  if (it.state !== "approved") return "";
  var ack = it.pm_ack, p = el("p", "rm-pm"), mark = el("span", "rm-pm-mark"), words, at, lead;
  mark.setAttribute("aria-hidden", "true");
  if (ack && !it.pm_waiting) { p.dataset.seen = "yes"; words = "Seen by the PM"; at = ack.at; lead = ""; }
  else if (ack) { p.dataset.seen = "again"; words = "Seen by the PM, not planned yet"; at = ack.at; lead = "seen "; }
  else { p.dataset.seen = "no"; words = "Not seen by the PM yet"; at = it.approved_at; lead = "approved "; }
  var when = el("span", "rm-pm-when");
  when.dataset.at = at || "";
  when.dataset.lead = lead;
  var text = el("span", "rm-pm-text", words + (ack && ack.note ? ": " + ack.note : ""));
  var body = el("span", "rm-pm-body");
  body.append(text, " ", when);
  p.append(mark, body);
  stamp(when);
  if (!ticker) ticker = setInterval(tick, 30000);
  return p;
}

var ticker = null;
function stamp(n) {
  var t = n.dataset.at ? since(n.dataset.at, Date.now()) : "";
  var s = t ? n.dataset.lead + t : "";
  if (n.textContent !== s) n.textContent = s;
}
function tick() {
  var all = document.querySelectorAll(".rm-pm-when");
  if (!all.length) { clearInterval(ticker); ticker = null; return; }
  all.forEach(stamp);
}

export function taskCount(it, sprint) {
  if (it && typeof it.task_count === "number") return it.task_count;
  if (it && Array.isArray(it.tasks)) return it.tasks.length;
  if (it && typeof it.tasks === "number") return it.tasks;
  if (!sprint) return null;
  return countTasks(state.tasks.filter(function (t) { return t.sprint === sprint.name && (!t.project || t.project === state.project); })).total;
}

// {done, total} for a planned row: the item's progress, else the board's
// tasks in its sprint; done is null when only a count is known.
export function taskDone(it, sprint) {
  var p = it && it.progress;
  if (p && typeof p.total === "number") return { done: p.done, total: p.total, shared: p.shared_with || [] };
  if (it) { var n = taskCount(it, sprint); return n === null ? null : { done: null, total: n, shared: [] }; }
  if (!sprint) return null;
  var c = countTasks(state.tasks.filter(function (t) { return t.sprint === sprint.name && (!t.project || t.project === state.project); }));
  return { done: c.done, total: c.total, shared: [] };
}

// "2/5 tasks done", "No tasks yet", or "3 tasks" when done is unknown.
export function doneText(c) {
  if (!c.total) return "No tasks yet";
  if (c.done === null || c.done === undefined) return plural(c.total, "task");
  return c.done + "/" + plural(c.total, "task") + " done";
}

// "Shares its sprint with goal #3, counts its own tasks": an old sprint
// holding two goals (docs/roadmap.md, section 17).
export function sharedText(ids) {
  var g = ids.map(function (i) { return "#" + i; }).join(" and ");
  return "Shares its sprint with goal" + (ids.length === 1 ? " " : "s ") + g + ", counts its own tasks";
}

// The planned group: the board's open sprints, then goals planned into an
// open sprint the board doesn't list yet.
export function plannedEntries(d) {
  var planned = d.items.filter(function (i) { return i.state === "planned"; }), out = [], used = {};
  state.sprints.forEach(function (s) {
    if (s.status !== "active" && s.status !== "planned") return;
    var its = planned.filter(function (i) { return i.sprint === s.name; }), sp = { name: s.name, status: s.status, goal: s.goal || "" };
    // A sprint the PM planned two goals into shows a row for each.
    if (!its.length) out.push({ key: "s:" + s.name, sprint: sp, item: null });
    its.forEach(function (i, k) {
      used[i.id] = true;
      out.push({ key: k ? "i:" + i.id : "s:" + s.name, sprint: sp, item: i });
    });
  });
  planned.forEach(function (i) {
    if (used[i.id] || i.sprint_status === "closed" || !i.sprint_status) return;
    out.push({ key: "i:" + i.id, sprint: { name: i.sprint, status: i.sprint_status, goal: "" }, item: i });
  });
  return out;
}

// nextName: the first planned sprint in run order ("Runs next" on its row).
export function plannedRow(e, n, nextName) {
  var li = el("li", "rm-item is-planned"), card = el("div", "rm-card"), it = e.item, s = e.sprint;
  li.dataset.key = e.key;
  var head = el("div", "rm-card-head"), now = s.status === "active";
  head.append(el("span", "rm-title", it ? it.title : sprintText(s.goal) || sprintLabel(s.name)));
  // The group says "Planned"; only the sprint under way gets a word.
  if (now) head.append(tone(el("span", "badge rm-state", "Now"), "accent"));
  var tasks = taskDone(it, s), bits = [sprintLabel(s.name)], acts = el("div", "rm-acts");
  if (s.name === nextName) bits.push("Runs next");
  if (tasks !== null) bits.push(doneText(tasks));
  if (tasks && tasks.shared.length) bits.push(sharedText(tasks.shared));
  if (tasks && tasks.shared.length) li.dataset.shared = "yes";
  var open = sprintButton(state.project, s.name);
  open.textContent = "Open on the board";
  open.setAttribute("aria-label", "Open " + sprintLabel(s.name, true) + " on the board");
  acts.append(open);
  card.append(head, text("rm-goal", it ? it.goal : ""), foot(it, bits, acts, true));
  li.append(node(n), card);
  return li;
}

// The wait lines under the approved group's note: the goals waiting on the
// PM (not acknowledged, or acknowledged too long ago), as a request waiting
// on the PM shows it, from the oldest. Rebuilt only when that time or the
// count changes. While no PM session runs (the alert), the unseen goals'
// marks take the alert's colour (css/800-roadmap.css, :has()).
var waitBox = null, waitSig = "";
export function paintWaiting(group, approved) {
  var times = approved.map(function (i) { return i.pm_waiting && i.pm_waiting.since; }).filter(Boolean).sort();
  var first = times[0] || "", sig = state.project + "|" + first + "|" + times.length;
  if (sig === waitSig && (!waitBox || waitBox.isConnected)) return;
  waitSig = sig;
  if (waitBox) { waitBox.remove(); waitBox = null; }
  if (!first) return;
  var r = { project: state.project, pm_heard: "waiting", pm_waiting: { since: first }, pm_checked: null, pm_session: null,
            goals: times.length };
  function show() {
    if (waitSig !== sig) return;
    if (waitBox) waitBox.remove();
    waitBox = waitLines(r);
    if (!waitBox) return;
    waitBox.classList.add("rm-wait");
    var note = group.querySelector(".rm-group-note");
    if (note) note.after(waitBox); else group.append(waitBox);
  }
  show();
  api("GET", "/api/projects/" + enc(state.project) + "/pm-check").then(function (c) {
    r.pm_checked = c.pm_checked;
    r.pm_session = c.pm_session;
    show();
  }, function () { /* the lines still say how long it has waited */ });
}
