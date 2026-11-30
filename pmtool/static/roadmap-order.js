// PM local board: reordering the Roadmap's goals (roadmap-list.js).
// Positions run 1..N over every goal that isn't removed (docs/roadmap.md,
// "Positions"), and the page shows them in groups by state; a goal moves
// only inside its own group, so a move is "to the position of the goal it
// passes" (POST .../items/<id>/move {to}):
//   - keyboard: Alt+Up/Down anywhere on a goal, or Up/Down on its grip,
//     one place; with Shift, to the top or bottom of its group;
//   - mouse, pen and touch: drag a goal by its grip (pointer events, so it
//     works on touch screens too); a line shows where it would go, Esc
//     cancels, and the drop sends one move.
// Planned goals (their sprint has not started) move too, by sprint: the
// body is {before}, {after} or {top} (plannedStep, plannedAt); the rows of
// the active sprint and of sprints with no goal are fixed (data-fixed) and
// never a drop target, so nothing is dropped above a sprint that started.
// Nothing here writes: it works out the body and hands it to a callback.
import { el } from "/core.js";

var DRAG_PX = 4;

// The `to` that puts `it` between before and after (either may be null),
// or null when it is already there.
export function placeBetween(it, before, after) {
  if (after && after.position < it.position) return after.position;
  if (before && before.position > it.position) return before.position;
  return null;
}

// The `to` for a keyboard move: dir -1 up, 1 down; far: to the end.
export function stepTo(list, it, dir, far) {
  var i = list.indexOf(it);
  if (i < 0) return null;
  if (far) return dir < 0 ? placeBetween(it, null, list[0] === it ? null : list[0])
                          : placeBetween(it, list[list.length - 1] === it ? null : list[list.length - 1], null);
  var j = i + dir;
  if (j < 0 || j >= list.length) return null;
  return dir < 0 ? placeBetween(it, null, list[j]) : placeBetween(it, list[j], null);
}

// Planned goals move as their sprint's block (docs/roadmap.md, section
// 15): `rows` are the planned group's rows in run order, {n, id, sprint,
// movable}. The move's body that puts goal `id` one block up or down
// (far: to the top, or after the last), or at row number `n` (the
// page's own numbers); null when it is already there.
function blocks(rows) {
  var out = [];
  rows.forEach(function (r) {
    if (!r.movable) return;
    var b = out[out.length - 1];
    if (b && b.sprint === r.sprint) b.ids.push(r.id); else out.push({ sprint: r.sprint, ids: [r.id], n: r.n });
  });
  return out;
}

function blockOf(bs, id) {
  for (var i = 0; i < bs.length; i++) if (bs[i].ids.indexOf(id) >= 0) return i;
  return -1;
}

export function plannedStep(rows, id, dir, far) {
  var bs = blocks(rows), i = blockOf(bs, id);
  if (i < 0) return null;
  if (dir < 0) return i === 0 ? null : far ? { top: true } : { before: bs[i - 1].ids[0] };
  if (i === bs.length - 1) return null;
  var to = far ? bs[bs.length - 1] : bs[i + 1];
  return { after: to.ids[to.ids.length - 1] };
}

export function plannedAt(rows, id, n) {
  var bs = blocks(rows), i = blockOf(bs, id);
  if (i < 0) return null;
  var me = bs[i];
  if (n < me.n) {
    var up = bs.filter(function (b) { return b.n >= n && b.n < me.n; })[0];
    return up ? { before: up.ids[0] } : null;
  }
  var down = bs.filter(function (b) { return b.n <= n && b.n > me.n; }).pop();
  return down ? { after: down.ids[down.ids.length - 1] } : null;
}

// The key of a keyboard move, or null: {dir, far}.
export function moveKey(e, onGrip) {
  if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return null;
  if (e.ctrlKey || e.metaKey) return null;
  if (!e.altKey && !onGrip) return null;
  return { dir: e.key === "ArrowUp" ? -1 : 1, far: e.shiftKey };
}

// ------------------------------------------------------------ dragging

var line = null, drag = null;

function showLine(ol, others, index) {
  if (!line) {
    line = el("div", "rm-drop-line");
    line.setAttribute("aria-hidden", "true");
    document.body.append(line);
  }
  var box = ol.getBoundingClientRect(), y;
  if (!others.length) y = box.top + 2;
  else if (index < others.length) y = others[index].getBoundingClientRect().top - 4;
  else y = others[others.length - 1].getBoundingClientRect().bottom + 4;
  line.style.top = Math.round(y + window.scrollY - 1) + "px";
  line.style.left = Math.round(box.left + window.scrollX) + "px";
  line.style.width = Math.round(box.width) + "px";
  line.hidden = false;
}

function hideLine() { if (line) line.hidden = true; }

function indexAt(others, y) {
  for (var i = 0; i < others.length; i++) {
    var r = others[i].getBoundingClientRect();
    if (y < r.top + r.height / 2) return i;
  }
  return others.length;
}

function end(drop) {
  var d = drag;
  drag = null;
  hideLine();
  window.removeEventListener("pointermove", onMove, true);
  window.removeEventListener("pointerup", onUp, true);
  window.removeEventListener("pointercancel", onCancel, true);
  window.removeEventListener("keydown", onKey, true);
  if (!d) return;
  d.li.classList.remove("is-dragging");
  document.documentElement.classList.remove("rm-dragging");
  if (drop && d.moved) d.onDrop(d.li, d.others.map(function (n) { return n.dataset.id; }), d.index);
}

function onMove(e) {
  if (!drag || e.pointerId !== drag.pointer) return;
  if (!drag.moved) {
    if (Math.abs(e.clientY - drag.y0) < DRAG_PX && Math.abs(e.clientX - drag.x0) < DRAG_PX) return;
    drag.moved = true;
    drag.li.classList.add("is-dragging");
    document.documentElement.classList.add("rm-dragging");
  }
  e.preventDefault();
  drag.index = indexAt(drag.others, e.clientY);
  showLine(drag.ol, drag.others, drag.index);
}

function onUp(e) { if (drag && e.pointerId === drag.pointer) { if (drag.moved) e.preventDefault(); end(true); } }
function onCancel() { end(false); }
function onKey(e) { if (e.key === "Escape" && drag) { e.preventDefault(); e.stopPropagation(); end(false); } }

// A pointerdown on a grip: track it; onDrop(li, otherIds, index) after a
// real drag (index: the place among the group's other goals).
export function startDrag(e, li, onDrop) {
  if (e.button !== 0 || drag) return;
  var ol = li.parentNode;
  drag = { li: li, ol: ol, pointer: e.pointerId, x0: e.clientX, y0: e.clientY, moved: false, index: 0, onDrop: onDrop,
           others: Array.prototype.filter.call(ol.children, function (n) { return n !== li && n.dataset.id && !n.dataset.fixed; }) };
  window.addEventListener("pointermove", onMove, true);
  window.addEventListener("pointerup", onUp, true);
  window.addEventListener("pointercancel", onCancel, true);
  window.addEventListener("keydown", onKey, true);
}

export function dragging() { return !!(drag && drag.moved); }
