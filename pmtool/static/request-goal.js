// PM local board: goal requests ("planner mode" of Ask the PM,
// pmtool/request_goal.py). When the assistant decides a request is a big
// goal it files no tasks and hands the goal to the PM, who plans it as a
// sprint. This module draws that on the request card:
//   - in the Ask box (ask-view.js's result): "Handed to the PM to plan"
//     with the goal (title, outcome, the pieces of work the assistant
//     sees, constraints), then once the PM planned it "Planned as sprint
//     X" with an "Open sprint X" button and the sprint's tasks;
//   - in the Requests panel and the Ask box's list of requests
//     (requests.js, ask-view.js): a line under the row naming the sprint
//     and its tasks, with the same button.
// "Open sprint" closes the box or panel, goes to the board (and the
// request's project) and selects the sprint in the Sprint picker (planned
// sprints are listed there). Every value is rendered with textContent.
import { $, SPRINT_PREFIX, el, feature, showNotice, state } from "/core.js";
import { announce } from "/keys.js";
import { sprintLabel } from "/sprint-label.js";

var TRIES = 20, TRY_MS = 150;

function pickSprint(name) {
  var sel = $("sprint"), want = SPRINT_PREFIX + name;
  if (!sel || !Array.prototype.some.call(sel.options, function (o) { return o.value === want; })) return false;
  if (sel.value !== want) {
    sel.value = want;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return true;
}

// Show sprint `name` of `project` on the board.
export function openSprint(project, name) {
  var ask = $("ask");
  if (ask && ask.open) ask.close();
  if (state.view !== "board" && $("nav-board")) $("nav-board").click();  // also from /inbox
  var proj = $("project");
  if (project && state.project !== project && proj) {
    proj.value = project;
    proj.dispatchEvent(new Event("change", { bubbles: true }));
  }
  var n = 0;
  (function attempt() {
    if (pickSprint(name)) {
      announce("Showing " + sprintLabel(name, true));
      var board = $("board");
      if (board) board.scrollIntoView({ block: "start" });
      return;
    }
    if (++n < TRIES) { setTimeout(attempt, TRY_MS); return; }
    showNotice(sprintLabel(name) + " isn't in the Sprint picker any more (it may have been closed: turn on Show closed).");
  })();
}

export function sprintButton(project, name, before) {
  var b = el("button", "link goal-open", "Open " + sprintLabel(name, true));
  b.type = "button";
  b.addEventListener("click", function () { if (before) before(); openSprint(project, name); });
  return b;
}

function section(heading, id) {
  var s = el("section", "ask-sec goal-sec"), h = el("h3", null, heading);
  if (id) { h.id = id; h.tabIndex = -1; }
  s.append(h);
  return s;
}

function list(items) {
  var ul = el("ul", "ask-list");
  items.forEach(function (t) { ul.append(el("li", null, t)); });
  return ul;
}

// The goal and, once planned, the plan: sections for ask-view.js's result.
// taskItem(t, onOpen) draws one task (ask-view.js's).
export function goalSections(v, project, taskItem, onOpen) {
  var out = [], g = v.goal, p = v.plan;
  if (g) {
    var s = section(p ? "The goal" : "Handed to the PM to plan");
    s.append(el("p", "goal-title", g.title));
    if (g.outcome) s.append(el("p", "ask-prose", g.outcome));
    if (g.outline && g.outline.length) {
      s.append(el("p", "muted small", "The pieces of work the assistant sees (the PM decides the tasks):"), list(g.outline));
    } else if (!p) {
      s.append(el("p", "muted small", "The assistant saw no pieces of work yet: the PM breaks it down."));
    }
    if (g.constraints && g.constraints.length) {
      s.append(el("p", "muted small", "Limits you gave:"), list(g.constraints));
    }
    out.push(s);
  }
  if (p) {
    var ps = section("Planned as " + sprintLabel(p.sprint, true));
    var line = el("p", "goal-plan-line");
    var n = p.tasks.filter(function (t) { return t.exists; }).length;
    line.append(document.createTextNode((p.new_sprint ? "A new sprint" : "An existing sprint") + ", " +
                (p.sprint_status || "deleted") + ", with " + n + " task" + (n === 1 ? "" : "s") + ". "));
    if (p.sprint_status) line.append(sprintButton(project, p.sprint));
    ps.append(line);
    if (p.tasks.length) {
      var ul = el("ul", "ask-tasks");
      p.tasks.forEach(function (t) { ul.append(taskItem(t, onOpen)); });
      ps.append(ul);
    }
    out.push(ps);
  }
  return out;
}

// The line under a request row (requests.js, ask-view.js's list), or null.
// before(): what to close first.
export function planLine(r, before) {
  var p = r.plan;
  if (!p && !(r.goal && r.phase !== "closed" && r.status !== "declined" && r.label !== "Withdrawn")) return null;
  var d = el("div", "goal-row");
  if (!p) {
    d.append(el("span", null, "Goal: " + r.goal.title));
    return d;
  }
  var titles = p.tasks.filter(function (t) { return t.exists; }).map(function (t) { return t.title; });
  d.append(el("span", "goal-row-text", sprintLabel(p.sprint) + (p.sprint_status ? "" : " (deleted)") + ": " +
    (titles.length ? titles.length + " task" + (titles.length === 1 ? "" : "s") + ": " + titles.join(", ") : "no tasks")));
  if (p.sprint_status) d.append(sprintButton(r.project, p.sprint, before));
  return d;
}

feature({ name: "request-goal", order: 630, ui: { goalPlanLine: planLine } });
