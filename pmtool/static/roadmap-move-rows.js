// PM local board: the move controls on the Roadmap's rows (roadmap-list.js
// builds the rows; roadmap-move.js moves). Every goal that has not started
// gets them, whether proposed, approved or planned:
//   - the grip (drag it; Up/Down while it has focus), Alt+Up/Down anywhere
//     on the goal and Alt+Shift+Up/Down to the top or bottom, as the
//     board's Manual order does for cards;
//   - Move (the menu: top, up, down, to position…) and, on a phone, Move
//     up / Move down buttons (roadmap-move-menu.js).
// Proposed and approved goals move inside their own group ({to}); a
// planned goal moves with its sprint among the planned sprints ({before},
// {after}, {top}: roadmap-order.js), so "up" means "runs earlier".
// What cannot move is fixed, visibly and in words: the active sprint's
// row, a planned sprint with no roadmap goal (it keeps its slot) and the
// closed sprints' goals have no grip and no Move, and say why on hover and
// to screen readers ("Sprint 20 is running: its goal cannot be moved").
import { el } from "/core.js";
import { announce } from "/keys.js";
import { sprintLabel } from "/sprint-label.js";
import { current, findItem, items } from "/roadmap-data.js";
import { plannedEntries } from "/roadmap-rows.js";
import { moveKey, placeBetween, plannedAt, plannedStep, startDrag, stepTo } from "/roadmap-order.js";
import { moveGoal } from "/roadmap-move.js";
import { moveButton, positionForm, stepButtons } from "/roadmap-move-menu.js";

function q(t) { return "“" + t + "”"; }

// The planned group's rows in run order: {n, id, sprint, movable}.
export function plannedRows() {
  var d = current();
  if (!d) return [];
  return plannedEntries(d).map(function (e, i) {
    return { n: i + 1, id: e.item ? e.item.id : null, sprint: e.sprint.name, movable: !!e.item && e.sprint.status === "planned" };
  });
}

// Why a planned row can't move, or "" when it can.
export function fixedReason(sprint, item) {
  if (sprint.status === "active") return sprintLabel(sprint.name) + " is running: its goal cannot be moved";
  if (sprint.status === "closed") return sprintLabel(sprint.name) + " is closed: its goal cannot be moved";
  if (!item) return sprintLabel(sprint.name) + " has no roadmap goal: it keeps its place in the run order";
  return "";
}

function toBody(x) { return x === null || x === undefined ? null : { to: x }; }

// What the menu, the phone buttons and the keys can do for `it` now.
export function spec(it) {
  if (it.state === "planned") {
    var rows = plannedRows(), mine = rows.filter(function (r) { return r.id === it.id; })[0];
    var mov = rows.filter(function (r) { return r.movable; });
    if (!mine || !mov.length) return { top: null, up: null, down: null, lo: 0, hi: 0, here: 0, at: function () { return null; } };
    return { top: plannedStep(rows, it.id, -1, true), up: plannedStep(rows, it.id, -1, false),
             down: plannedStep(rows, it.id, 1, false), lo: mov[0].n, hi: mov[mov.length - 1].n, here: mine.n,
             at: function (n) { return plannedAt(rows, it.id, n); } };
  }
  var group = items(it.state), start = plannedRows().length + 1 + (it.state === "proposed" ? items("approved").length : 0);
  var idx = group.map(function (g) { return g.id; }).indexOf(it.id);
  var cur = group[idx] || it;
  return { top: toBody(stepTo(group, cur, -1, true)), up: toBody(stepTo(group, cur, -1, false)),
           down: toBody(stepTo(group, cur, 1, false)), lo: start, hi: start + group.length - 1, here: start + idx,
           at: function (n) {
             var j = n - start, other = group[j];
             if (!other || j === idx) return null;
             return toBody(j < idx ? placeBetween(cur, null, other) : placeBetween(cur, other, null));
           } };
}

function run(id, li) {
  return function (body, sel) { return moveGoal(id, body, { li: li, sel: sel, how: "menu" }); };
}

function grip(it, li) {
  var b = el("button", "quiet rm-grip");
  b.type = "button";
  b.setAttribute("aria-label", "Move " + q(it.title) + ": drag, or use the up and down arrow keys" +
                 (it.state === "planned" ? " (its sprint moves with it)" : ""));
  b.title = "Drag to reorder, or Alt+↑ ↓";
  b.append(el("span", "rm-grip-dots"));
  b.addEventListener("pointerdown", function (e) {
    // A touch drag only from the grip (touch-action: none there), so a
    // finger anywhere else scrolls the page.
    startDrag(e, li, dropped);
  });
  b.addEventListener("click", function () {
    announce("Drag " + q(it.title) + " to move it, or use the up and down arrow keys");
  });
  return b;
}

// A fixed row's mark, where the grip would be: a small lock with the
// reason as its name and tooltip.
function fixedMark(reason) {
  var s = el("span", "rm-fixed");
  s.setAttribute("role", "img");
  s.setAttribute("aria-label", reason);
  s.title = reason;
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("width", "14");
  svg.setAttribute("height", "14");
  svg.setAttribute("aria-hidden", "true");
  var p = document.createElementNS(NS, "path");
  p.setAttribute("d", "M4.5 7V5a3.5 3.5 0 0 1 7 0v2M3.5 7h9v6.5h-9z");
  svg.append(p);
  s.append(svg);
  return s;
}

// Put the controls on a row: `entry` is the planned group's entry for a
// planned row (roadmap-rows.js plannedEntries), null for the others.
export function decorate(li, it, entry) {
  var head = li.querySelector(".rm-card-head"), acts = li.querySelector(".rm-acts");
  var reason = entry ? fixedReason(entry.sprint, it) : "";
  if (reason) {
    li.dataset.fixed = "true";
    li.classList.add("is-fixed");
    li.title = reason;
    head.prepend(fixedMark(reason));
    return li;
  }
  if (!it) return li;
  li.dataset.id = String(it.id);
  var opts = { spec: function () { return spec(findItem(it.id) || it); }, run: run(it.id, li),
               askPosition: function (s) { positionForm(li, it, s, { run: run(it.id, li), back: function () { focusIn(li, ".rm-move"); } }); } };
  head.prepend(grip(it, li));
  head.querySelector(".rm-title").after(stepButtons(it, opts));
  if (acts) acts.prepend(moveButton(it, opts));
  return li;
}

function focusIn(li, sel) {
  var n = li.isConnected && li.querySelector(sel);
  if (n) n.focus({ preventScroll: true });
}

// A drop: `otherIds` are the group's other movable rows, `index` the place
// among them.
export function dropped(li, otherIds, index) {
  var it = findItem(Number(li.dataset.id));
  if (!it) return;
  var ctx = { li: li, sel: ".rm-grip", how: "drag" };
  if (it.state === "planned") {
    var rows = Array.prototype.filter.call(li.parentNode.children, function (n) { return n.dataset.id && !n.dataset.fixed; });
    if (index === rows.indexOf(li)) return; // dropped where it was
    var body = index < otherIds.length ? { before: Number(otherIds[index]) } : { after: Number(otherIds[otherIds.length - 1]) };
    moveGoal(it.id, body, ctx);
    return;
  }
  var others = otherIds.map(function (x) { return findItem(Number(x)); });
  moveGoal(it.id, toBody(placeBetween(it, others[index - 1] || null, others[index] || null)), ctx);
}

// Alt+arrows on a goal, arrows on its grip. Returns true when handled.
export function keyMove(e, li) {
  var k = moveKey(e, e.target.classList.contains("rm-grip"));
  if (!k) return false;
  e.preventDefault();
  var it = findItem(Number(li.dataset.id));
  if (!it) return true;
  var sel = e.target.classList.contains("rm-grip") ? ".rm-grip" : null;
  if (!sel && e.target.matches("button")) sel = "." + e.target.className.split(" ").filter(function (c) { return /^rm-/.test(c); })[0];
  var s = spec(it), body = k.far ? (k.dir < 0 ? s.top : bottom(it, s)) : (k.dir < 0 ? s.up : s.down);
  moveGoal(it.id, body, { li: li, sel: sel, how: "key" });
  return true;
}

function bottom(it, s) {
  if (it.state === "planned") {
    var rows = plannedRows();
    return plannedStep(rows, it.id, 1, true);
  }
  return toBody(stepTo(items(it.state), findItem(it.id) || it, 1, true));
}
