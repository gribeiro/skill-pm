// PM local board: pieces of the Roadmap's rows (roadmap-list.js): the
// planned group, built from the board's own sprints (state.sprints, in
// their order: the active one, then the planned ones) with the roadmap goal
// each came from, and the small parts every row shares. A planned row is
// read only; "Open sprint" shows it on the board (request-goal.js). Its
// task count is the item's `tasks` when the API gives it (roadmap-handoff:
// a list or a number), else the board's tasks in that sprint. The
// "Waiting for the PM to plan" group says, with the request wait lines
// (request-wait.js), how long the oldest goal has waited for the PM and
// when the PM last checked (pm_waiting.since; docs/roadmap.md, section 14).
import { api, el, enc, state } from "/core.js";
import { sprintButton } from "/request-goal.js";
import { waitLines } from "/request-wait.js";
import { sprintLabel } from "/sprint-label.js";
import { who } from "/roadmap-data.js";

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

// The last line of a card: who proposed it (and edited it), extra bits
// first, then the card's buttons.
export function foot(it, extra, acts) {
  var bits = (extra || []).slice(), f = el("div", "rm-foot");
  if (it) {
    bits.push("Proposed by " + who(it.proposed_by, true));
    if (it.edited_by && it.edited_by !== it.proposed_by) bits.push("edited by " + who(it.edited_by, true));
  }
  f.append(el("p", "rm-meta", bits.join(" · ")), acts);
  return f;
}

export function taskCount(it, sprint) {
  if (it && Array.isArray(it.tasks)) return it.tasks.length;
  if (it && typeof it.tasks === "number") return it.tasks;
  if (!sprint) return null;
  return state.tasks.filter(function (t) { return t.sprint === sprint.name && (!t.project || t.project === state.project); }).length;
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

export function plannedRow(e, n) {
  var li = el("li", "rm-item is-planned"), card = el("div", "rm-card"), it = e.item, s = e.sprint;
  li.dataset.key = e.key;
  var head = el("div", "rm-card-head"), now = s.status === "active";
  head.append(el("span", "rm-title", it ? it.title : s.goal || sprintLabel(s.name)),
              tone(el("span", "badge rm-state", now ? "Now" : "Planned"), now ? "accent" : "neutral"));
  var tasks = taskCount(it, s), bits = [sprintLabel(s.name)], acts = el("div", "rm-acts");
  if (tasks !== null) bits.push(plural(tasks, "task"));
  acts.append(sprintButton(state.project, s.name));
  card.append(head, text("rm-goal", it ? it.goal : ""), foot(it, bits, acts));
  li.append(node(n), card);
  return li;
}

// The wait lines under the approved group's note: the oldest goal waiting
// on the PM (not acknowledged, or acknowledged too long ago), as a request
// waiting on the PM shows it. Rebuilt only when that time changes.
var waitBox = null, waitSig = "";
export function paintWaiting(group, approved) {
  var since = approved.map(function (i) { return i.pm_waiting && i.pm_waiting.since; }).filter(Boolean).sort()[0] || "";
  var sig = state.project + "|" + since;
  if (sig === waitSig && (!waitBox || waitBox.isConnected)) return;
  waitSig = sig;
  if (waitBox) { waitBox.remove(); waitBox = null; }
  if (!since) return;
  var r = { project: state.project, pm_heard: "waiting", pm_waiting: { since: since }, pm_checked: null, pm_session: null };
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
