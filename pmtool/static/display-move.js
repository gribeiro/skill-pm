// PM local board: moving cards in swimlane rows and in the list layout
// (display.js).
//   - dropping a card in another row's lane sets its status and that row's
//     value: priority, owner or sprint, or for labels adds the row's label
//     and removes the one of the row it came from. The squad can't be set
//     from the board, so a drop across squad rows only changes the status,
//     and says so. A drop inside the same row is drag.js's, as before;
//   - arrow keys follow what is on screen: in rows, Up/Down go through the
//     same lane of every row and Left/Right stay in the row; in the list,
//     Up/Down go through every row of the list and Left/Right jump to the
//     section before or after. Without rows or the list, keys.js does it all.
// Edits go through detail.js's optimistic edit() and undo.js's toast.
import { LANE_LABEL, LANES, boardEl, feature, findTask, state, ui } from "/core.js";
import { edit } from "/detail.js";
import { getDisplay, groupKeyOf } from "/display.js";
import { announce } from "/keys.js";
import { MAX_LABELS, labelsOf } from "/labels.js";
import { say } from "/undo.js";

var DRAG_TYPE = "application/x-pm-task"; // drag.js's

function name(t) { return t.title || t.slug || "Untitled task"; }

// ------------------------------------------------------------ drops

// The fields a drop in row `to` of grouping `g` sets, besides the status:
// {fields, note} (note: why the row's value stays as it is).
export function rowFields(t, g, from, to) {
  if (g === "squad") return { fields: {}, note: "The squad can't be changed from the board" };
  if (g === "priority" || g === "owner") {
    return to ? { fields: field(g, to) } : { fields: {}, note: "A task always has " + (g === "owner" ? "an owner" : "a priority") };
  }
  if (g === "sprint") return { fields: { sprint: to } };
  if (g === "label") {
    var names = labelsOf(t).filter(function (n) { return n !== from; });
    if (to && names.indexOf(to) < 0) names.push(to);
    if (names.length > MAX_LABELS) return { fields: {}, note: "A task has at most " + MAX_LABELS + " labels" };
    names.sort();
    return JSON.stringify(names) === JSON.stringify(labelsOf(t)) ? { fields: {} } : { fields: { labels: names } };
  }
  return { fields: {} };
}

function field(k, v) { var o = {}; o[k] = v; return o; }

function onDrop(e) {
  var types = e.dataTransfer && e.dataTransfer.types;
  if (!types || Array.prototype.indexOf.call(types, DRAG_TYPE) < 0) return;
  var lane = e.target.closest ? e.target.closest(".lane") : null;
  if (!lane || lane.dataset.groupKey === undefined) return;
  var id = e.dataTransfer.getData(DRAG_TYPE), t = id && findTask(id), g = getDisplay().group;
  if (!t || g === "none") return;
  var from = groupKeyOf(t, g), to = lane.dataset.groupKey;
  if (from === to) return; // the same row: drag.js's own drop
  e.preventDefault();
  e.stopPropagation();
  boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
  state.dragging = null;
  var status = lane.dataset.status, r = rowFields(t, g, from, to);
  var fields = (t.status || "backlog") !== status ? { status: status } : {};
  Object.assign(fields, r.fields);
  if (!Object.keys(fields).length) {
    say(r.note ? r.note + "; " + name(t) + " stays where it was" : name(t) + " is already there", id);
    if (state.renderQueued) ui.render();
    return;
  }
  var before = {};
  Object.keys(fields).forEach(function (k) { before[k] = t[k]; });
  edit(id, fields).then(function () {
    if (state.errors[id]) { announce("Couldn't move " + name(t) + ": " + state.errors[id]); return; }
    if (ui.edited) ui.edited(id, before, fields, !!r.note);
    if (r.note) announce(r.note + ": moved " + name(t) + " to " + (LANE_LABEL[status] || status) + " only");
  });
}

// ------------------------------------------------------------ arrow keys

function titles(root) { return Array.prototype.slice.call(root.querySelectorAll(".card-title")); }

function laneAt(row, i) {
  return row ? row.querySelector(':scope > .lane[data-status="' + LANES[i][0] + '"]') : null;
}

function statusIndex(s) {
  for (var i = 0; i < LANES.length; i++) if (LANES[i][0] === s) return i;
  return -1;
}

// The title to focus from title `c` for key `k`, or null.
function target(c, k, d) {
  var lane = c.closest(".lane"), up = k === "ArrowUp", down = k === "ArrowDown";
  if (d.layout === "list") {
    if (up || down) {
      var all = titles(boardEl), i = all.indexOf(c);
      return all[i + (down ? 1 : -1)] || null;
    }
    var lanes = Array.prototype.slice.call(boardEl.querySelectorAll(".lane")), dir = k === "ArrowRight" ? 1 : -1;
    for (var j = lanes.indexOf(lane) + dir; j >= 0 && j < lanes.length; j += dir) {
      var first = lanes[j].querySelector(".card-title");
      if (first) return first;
    }
    return null;
  }
  var row = c.closest(".swimlane");
  if (up || down) {
    var col = titles(boardEl).filter(function (n) { return n.closest(".lane").dataset.status === lane.dataset.status; });
    return col[col.indexOf(c) + (down ? 1 : -1)] || null;
  }
  var at = titles(lane).indexOf(c), step = k === "ArrowRight" ? 1 : -1;
  for (var s = statusIndex(lane.dataset.status) + step; s >= 0 && s < LANES.length; s += step) {
    var cards = laneAt(row, s) ? titles(laneAt(row, s)) : [];
    if (cards.length) return cards[Math.min(at, cards.length - 1)];
  }
  return null;
}

function onKey(e) {
  var d = getDisplay(), c = e.target, k = e.key;
  if (d.group === "none" && d.layout !== "list") return;
  if (!c.classList || !c.classList.contains("card-title")) return;
  if (e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return; // Shift+arrows: keys.js moves
  if (k !== "ArrowUp" && k !== "ArrowDown" && k !== "ArrowLeft" && k !== "ArrowRight") return;
  e.preventDefault();
  e.stopPropagation(); // keys.js walks the plain lanes
  var next = target(c, k, d);
  if (next) {
    next.focus({ preventScroll: true });
    next.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

function bindDisplayMove() {
  // Capture: before the lane's own listener (drag.js), and before keys.js.
  boardEl.addEventListener("drop", onDrop, true);
  boardEl.addEventListener("keydown", onKey, true);
}

feature({ name: "display-move", order: 232, bind: bindDisplayMove });
