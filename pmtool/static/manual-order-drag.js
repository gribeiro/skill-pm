// PM local board: dragging cards to a place in a lane, with Manual order on
// (manual-order.js). drag.js still starts the drag (by the card's grip) and
// handles lane drops; this listens on the window in the capture phase, so
// it runs before drag.js, display-move.js and bulk-edit.js:
//   - while a card is over a lane cell of its own row (any lane without
//     rows), a line shows where it would go (between the cards around the
//     pointer); the drop puts it there, with its new status if the lane is
//     another one, in one request;
//   - a selected card drags the whole selection (bulk-edit.js), which keeps
//     its internal order;
//   - a drop in another swimlane row is display-move.js's or bulk-edit.js's
//     as before (the row's value changes; the place in the cell doesn't);
//   - with another order on, a drop inside the card's own lane changes
//     nothing (as before) and says once "Switch to Manual order to arrange
//     cards".
import { boardEl, el, feature, findTask, state, ui } from "/core.js";
import { getDisplay, groupKeyOf } from "/display.js";
import { isSelected, selectedIds } from "/bulk-edit.js";
import { canArrange, hintOnce, isManual, placeAt } from "/manual-order.js";

var DRAG_TYPE = "application/x-pm-task"; // drag.js's
var line = null, target = null;

function hasTaskDrag(e) {
  var types = e.dataTransfer && e.dataTransfer.types;
  return !!types && Array.prototype.indexOf.call(types, DRAG_TYPE) >= 0;
}

function laneAt(e) {
  var lane = e.target && e.target.closest ? e.target.closest(".lane") : null;
  return lane && boardEl.contains(lane) ? lane : null;
}

// The tasks a drag of `id` moves: the selection when the card is in it.
function draggedTasks(id) {
  var t = findTask(id);
  if (!t) return [];
  if (!isSelected(id)) return [t];
  return selectedIds().map(findTask).filter(function (x) { return x && x.project === t.project; });
}

// Whether the drop in `lane` stays in the cards' own row (always, without rows).
function sameRow(tasks, lane) {
  var g = getDisplay().group;
  if (g === "none" || lane.dataset.groupKey === undefined) return true;
  return tasks.every(function (t) { return groupKeyOf(t, g) === lane.dataset.groupKey; });
}

// ------------------------------------------------------------ the line

function showLine(lane, others, index) {
  if (!line) {
    line = el("div", "rank-line");
    line.setAttribute("aria-hidden", "true");
    document.body.append(line);
  }
  var box = lane.getBoundingClientRect(), y, ref = others[index] || others[index - 1];
  if (!others.length) {
    var h = lane.querySelector("h2");
    y = h ? h.getBoundingClientRect().bottom + 4 : box.top + 8;
  } else {
    var r = ref.getBoundingClientRect();
    y = others[index] ? r.top - 3 : r.bottom + 3;
  }
  var card = (ref || lane).getBoundingClientRect();
  line.style.top = Math.round(Math.max(box.top, Math.min(box.bottom, y)) - 1) + "px";
  line.style.left = Math.round(ref ? card.left : box.left + 8) + "px";
  line.style.width = Math.round(ref ? card.width : box.width - 16) + "px";
  line.hidden = false;
}

function hideLine() {
  target = null;
  if (line) line.hidden = true;
}

// ------------------------------------------------------------ listeners

function onOver(e) {
  if (!hasTaskDrag(e)) return;
  var lane = laneAt(e), id = state.dragging;
  if (!lane || !id || !isManual() || !canArrange()) { hideLine(); return; }
  var moving = draggedTasks(id);
  if (!moving.length || !sameRow(moving, lane)) { hideLine(); return; }
  var ids = moving.map(function (t) { return t.id; });
  var others = Array.prototype.slice.call(lane.querySelectorAll(".card")).filter(function (c) {
    return ids.indexOf(c.dataset.id) < 0;
  });
  var index = others.length;
  for (var i = 0; i < others.length; i++) {
    var r = others[i].getBoundingClientRect();
    if (e.clientY < r.top + r.height / 2) { index = i; break; }
  }
  target = { lane: lane, index: index, moving: moving };
  showLine(lane, others, index);
}

function onDrop(e) {
  if (!hasTaskDrag(e)) return;
  var t = target, lane = laneAt(e), id = state.dragging;
  hideLine();
  if (!isManual()) {
    var task = id && findTask(id);
    if (task && lane && (task.status || "backlog") === lane.dataset.status && sameRow([task], lane)) hintOnce();
    return;
  }
  if (!t || t.lane !== lane) return;
  e.preventDefault();
  e.stopPropagation(); // drag.js, display-move.js and bulk-edit.js stay out
  boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
  state.dragging = null;
  placeAt(t.moving, lane, t.index).then(function (sent) {
    if (!sent && state.renderQueued) ui.render();
  });
}

function bindManualOrderDrag() {
  window.addEventListener("dragover", onOver, true);
  window.addEventListener("drop", onDrop, true);
  window.addEventListener("dragend", hideLine, true);
  document.addEventListener("dragleave", function (e) { if (!e.relatedTarget) hideLine(); });
}

feature({ name: "manual-order-drag", order: 391, bind: bindManualOrderDrag });
