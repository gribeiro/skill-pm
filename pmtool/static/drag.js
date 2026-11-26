// PM local board: drag and drop of cards between lanes.
// A card is dragged by its grip (a handle in its meta row, next to Move),
// not as a whole: Chrome makes a draggable element's text unselectable and
// Firefox won't start a drag on a <button>, so with only the grip draggable
// the title and notes can be selected with the mouse. The whole card is the
// drag image. The grip is for pointers (mouse, touch long-press): it isn't
// focusable and is hidden from assistive tech, because the Move button and
// Shift+arrows (keys.js) already move a card and say where it went.
// Moves go through detail.js's optimistic edit().
import { boardEl, el, findTask, state, ui } from "/core.js";
import { edit } from "/detail.js";

var DRAG_TYPE = "application/x-pm-task";

function name(t) { return t.title || t.slug || "Untitled task"; }

// The grip for card `c` (task `t`), with the card's drag listeners.
export function dragHandle(t, c) {
  var h = el("span", "drag-handle");
  h.draggable = true;
  h.setAttribute("aria-hidden", "true");
  h.title = "Drag " + name(t) + " to another lane";
  // The card listens, so a script's DragEvent on the card works too; a drag
  // that starts anywhere else in it (selected text) is the browser's own.
  c.addEventListener("dragstart", function (e) {
    if (e.target !== h && e.target !== c) return;
    state.dragging = t.id;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData(DRAG_TYPE, t.id);
    e.dataTransfer.setData("text/plain", t.title || t.id);
    if (e.target === h && e.dataTransfer.setDragImage) {
      var r = c.getBoundingClientRect();
      e.dataTransfer.setDragImage(c, e.clientX - r.left, e.clientY - r.top);
    }
    c.classList.add("dragging");
  });
  c.addEventListener("dragend", function (e) {
    if (e.target !== h && e.target !== c) return;
    state.dragging = null;
    c.classList.remove("dragging");
    boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
    if (state.renderQueued) ui.render();
  });
  return h;
}

// Whether click `e` on card `c` ends a text selection made by dragging
// across the card (so it shouldn't open the sheet). A click that didn't
// move still opens it, even on text selected before, and so does Enter or
// Space on the title (a click with detail 0).
var down = null;
document.addEventListener("pointerdown", function (e) { down = { x: e.clientX, y: e.clientY }; }, true);
export function selecting(c, e) {
  if (!e.detail) return false;
  var s = window.getSelection ? window.getSelection() : null;
  if (!s || s.isCollapsed || !s.toString() || !(c.contains(s.anchorNode) || c.contains(s.focusNode))) return false;
  return !down || Math.abs(e.clientX - down.x) > 3 || Math.abs(e.clientY - down.y) > 3;
}

function hasTaskDrag(e) {
  var types = e.dataTransfer && e.dataTransfer.types;
  return !!types && Array.prototype.indexOf.call(types, DRAG_TYPE) >= 0;
}

export function bindLaneDrop(lane) {
  lane.addEventListener("dragover", function (e) {
    if (!hasTaskDrag(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    lane.classList.add("drop");
  });
  lane.addEventListener("dragleave", function (e) {
    if (!lane.contains(e.relatedTarget)) lane.classList.remove("drop");
  });
  lane.addEventListener("drop", function (e) {
    if (!hasTaskDrag(e)) return;
    e.preventDefault();
    lane.classList.remove("drop");
    var id = e.dataTransfer.getData(DRAG_TYPE);
    state.dragging = null;
    var t = id && findTask(id), from = t && (t.status || "backlog"), to = lane.dataset.status;
    if (t) edit(id, { status: to }).then(function () {
      // An accepted move gets undo.js's toast with Undo.
      if (from !== to && !state.errors[id] && ui.edited) ui.edited(id, { status: from }, { status: to });
    });
    else if (state.renderQueued) ui.render();
  });
}
