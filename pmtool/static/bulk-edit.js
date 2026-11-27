// PM local board: select several cards and edit them together (the idea of
// Linear's multi-select). The model is bulk-model.js, the writes
// bulk-write.js, the bar at the bottom bulk-bar.js. Here:
//   - X toggles the focused card; Shift+X or Shift+Up/Down extend from the
//     anchor through the visually adjacent cards (one lane, a row's lane, or
//     the whole list layout); Cmd/Ctrl+A on a card picks its lane's cards;
//     Shift+click extends and Cmd/Ctrl+click toggles (plain clicks still
//     open the card, and text in a card still selects); Esc clears first;
//   - S/P/A (quick.js's pickers) and Shift+Left/Right act on the whole
//     selection; dragging one selected card by its grip moves them all
//     (with a count on the drag image), and a drop in a swimlane row sets
//     that row's value as a single drop does (display-move.js);
//   - on a phone or touch screen, "Select" in a card's Move menu (or card
//     menu) starts selecting; while anything is selected, taps on cards
//     toggle them. Long-press is left to the browser (quick.js keeps the
//     native menu there, drag.js the grip's drag);
//   - the selection is task ids: it survives polls and re-renders, drops
//     tasks that leave the board and clears on a project, sprint, squad or
//     saved view change.
// Selected cards get a check box (shown on every card while selecting) and
// "Selected" in the title button's description: the board is not a grid or
// listbox (cards are articles whose title buttons share a roving tabindex),
// so aria-selected isn't valid there and a native check box per card is.
import { $, LANES, boardEl, cssEscape, el, feature, findTask, state } from "/core.js";
import { getDisplay, groupKeyOf } from "/display.js";
import { announce, moveAction, typing } from "/keys.js";
import { cardAction, quickGroup } from "/quick.js";
import { currentView } from "/views.js";
import { selectedText, selection } from "/bulk-model.js";
import { batchEdit } from "/bulk-write.js";

var DRAG_TYPE = "application/x-pm-task"; // drag.js's
var TAP_QUERY = "(max-width: 640px), (pointer: coarse)";
var sel = selection(), listeners = [], dragIds = null, descEl = null;
var tapMq = window.matchMedia ? window.matchMedia(TAP_QUERY) : null;

function name(t) { return t.title || t.slug || "Untitled task"; }
function cardOf(id) { return boardEl.querySelector('.card[data-id="' + cssEscape(id) + '"]'); }
function cardsIn(root) { return Array.prototype.slice.call(root.querySelectorAll(".card")); }
function ids(cards) { return cards.map(function (c) { return c.dataset.id; }); }
function focusedCard() {
  var a = document.activeElement;
  return a && a !== document.body && boardEl.contains(a) && a.closest ? a.closest(".card") : null;
}

// ------------------------------------------------------------ public

export function selectedIds() { return sel.list(); }
export function selectionSize() { return sel.size(); }
export function isSelected(id) { return sel.has(id); }
export function onSelection(fn) { listeners.push(fn); }

// The first selected card on the board (where a picker opens without focus).
export function firstSelectedCard() {
  return cardsIn(boardEl).filter(function (c) { return sel.has(c.dataset.id); })[0] || null;
}

export function clearSelection(quiet) {
  if (!sel.clear()) return;
  changed();
  if (!quiet) announce("Selection cleared");
}

// Every visible card of `lane` (a .lane element).
export function selectLane(lane) {
  if (!lane) return;
  var list = ids(cardsIn(lane));
  if (!list.length) { announce("No cards in this lane"); return; }
  sel.add(list);
  changed(true);
}

// The lane of the focused card, else of the first selected one.
export function currentLane() {
  var c = focusedCard() || firstSelectedCard();
  return c ? c.closest(".lane") : null;
}

export function toggleCard(id) {
  sel.toggle(id);
  changed(true);
}

// ------------------------------------------------------------ the cards

function changed(say) {
  sync();
  listeners.forEach(function (fn) { fn(sel.size()); });
  if (say) announce(sel.size() ? selectedText(sel.size()) : "Selection cleared");
}

// The cards along which `card` extends: its lane, or in the list layout
// every card of the list.
function seqOf(card) {
  return ids(cardsIn(getDisplay().layout === "list" ? boardEl : card.closest(".lane")));
}

function extendTo(card) {
  sel.extend(seqOf(card), card.dataset.id);
  changed(true);
}

function checkFor(c, t) {
  var pick = c.querySelector(".bulk-pick");
  if (!pick) {
    pick = el("label", "bulk-pick");
    var box = el("input", "bulk-check");
    box.type = "checkbox";
    box.tabIndex = -1; // keyboard users press X; keeps the Tab stops as they are
    pick.append(box);
    var head = c.querySelector(".head");
    (head || c).prepend(pick);
  }
  var input = pick.firstChild, label = "Select " + name(t);
  if (input.getAttribute("aria-label") !== label) input.setAttribute("aria-label", label);
  return input;
}

// After every render: the selected state on each card, check boxes while
// selecting, and the selection pruned to the cards still on the board.
function sync() {
  var on = sel.size() > 0, seen = {};
  cardsIn(boardEl).forEach(function (c) {
    var id = c.dataset.id, t = findTask(id), yes = sel.has(id);
    seen[id] = true;
    if (c.classList.contains("bulk-selected") !== yes) c.classList.toggle("bulk-selected", yes);
    var title = c.querySelector(".card-title"), pick = c.querySelector(".bulk-pick");
    if (on && t) {
      var box = checkFor(c, t);
      if (box.checked !== yes) box.checked = yes;
    } else if (pick) pick.remove();
    if (title) {
      var d = (title.getAttribute("aria-describedby") || "").split(" ").filter(function (x) { return x && x !== "bulk-desc"; });
      if (yes) d.unshift("bulk-desc");
      var v = d.join(" ");
      if (title.getAttribute("aria-describedby") !== v) title.setAttribute("aria-describedby", v);
    }
  });
  if (on) boardEl.dataset.selecting = ""; else if (boardEl.hasAttribute("data-selecting")) boardEl.removeAttribute("data-selecting");
  document.body.classList.toggle("bulk-on", on);
  return seen;
}

function scopeKey() {
  var v = null;
  try { v = currentView().id; } catch (e) { v = null; }
  return [state.gen, state.project, state.sprint, state.view, state.squad, v].join("\n");
}

function render() {
  if (sel.scope(scopeKey())) { changed(); return; }
  if (state.dragging) return;
  var seen = sync();
  var gone = sel.size() ? sel.prune(function (id) { return !!seen[id] && !!findTask(id); }) : [];
  if (gone.length) changed();
}

// ------------------------------------------------------------ keys

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.altKey) return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var c = focusedCard(), k = e.key;
  if (!c) return;
  if ((k === "x" || k === "X") && !e.ctrlKey && !e.metaKey && !e.repeat) {
    e.preventDefault();
    if (e.shiftKey) extendTo(c);
    else toggleCard(c.dataset.id);
  } else if ((k === "a" || k === "A") && (e.ctrlKey || e.metaKey) && !e.shiftKey) {
    e.preventDefault();
    selectLane(c.closest(".lane"));
  }
}

// Shift+Up/Down extend; Shift+Left/Right on a selected card move them all
// (before keys.js, which moves one card).
function onBoardKey(e) {
  var t = e.target, k = e.key;
  if (!e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return;
  if (!t.classList || !t.classList.contains("card-title")) return;
  var card = t.closest(".card"), id = card.dataset.id;
  if (k === "ArrowUp" || k === "ArrowDown") {
    e.preventDefault();
    e.stopPropagation();
    var seq = seqOf(card), next = seq[seq.indexOf(id) + (k === "ArrowDown" ? 1 : -1)];
    if (sel.anchor() === null || seq.indexOf(sel.anchor()) < 0 || !sel.size()) sel.extend(seq, id);
    if (next) {
      sel.extend(seq, next);
      var n = cardOf(next).querySelector(".card-title");
      n.focus({ preventScroll: true });
      n.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    changed(true);
  } else if ((k === "ArrowLeft" || k === "ArrowRight") && sel.has(id) && sel.size() > 1) {
    e.preventDefault();
    e.stopPropagation();
    var task = findTask(id), at = -1;
    LANES.forEach(function (l, i) { if (l[0] === ((task && task.status) || "backlog")) at = i; });
    var j = at + (k === "ArrowLeft" ? -1 : 1);
    if (j >= 0 && j < LANES.length) batchEdit(sel.list(), { status: LANES[j][0] });
  }
}

// Esc clears the selection before anything else Esc does on the board (the
// Activity rail, the search box). Menus and dialogs keep their own Esc.
function onEscape(e) {
  if (e.key !== "Escape" || !sel.size() || e.defaultPrevented || e.isComposing) return;
  var t = e.target;
  if (typing(t) || document.querySelector("dialog[open]")) return;
  var bar = $("bulk-bar");
  var mine = t === document.body || boardEl.contains(t) || (bar && bar.contains(t));
  if (!mine || (t.closest && t.closest('[role="menu"], [role="dialog"], .bulk-confirm:not([hidden])'))) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  clearSelection();
}

// ------------------------------------------------------------ clicks

function tapMode() { return sel.size() > 0 && !!tapMq && tapMq.matches; }

function onClick(e) {
  var c = e.target.closest ? e.target.closest(".card") : null;
  if (!c || !findTask(c.dataset.id)) return;
  var id = c.dataset.id;
  if (e.target.closest(".bulk-pick")) {
    e.preventDefault();
    e.stopPropagation();
    toggleCard(id);
    return;
  }
  if (e.target.closest("a, input, select, textarea, .move, .drag-handle")) return;
  var mod = e.metaKey || e.ctrlKey;
  if (!mod && !e.shiftKey && !tapMode()) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.shiftKey && !mod) extendTo(c); else toggleCard(id);
  var title = c.querySelector(".card-title");
  if (title && !tapMode()) title.focus({ preventScroll: true });
}

// Shift+press would extend the page's text selection: not on a card.
function onMouseDown(e) {
  if (!e.shiftKey || e.button !== 0 || !e.target.closest) return;
  if (e.target.closest(".card") && !e.target.closest("a, input, select, textarea, .drag-handle")) e.preventDefault();
}

// ------------------------------------------------------------ drag

function onDragStart(e) {
  dragIds = null;
  var c = e.target.closest ? e.target.closest(".card") : null;
  if (!c || !sel.has(c.dataset.id) || sel.size() < 2) return;
  dragIds = sel.list();
  boardEl.querySelectorAll(".card.bulk-selected").forEach(function (n) { n.classList.add("bulk-dragging"); });
  if (!e.dataTransfer || !e.dataTransfer.setDragImage) return;
  // The card with a count badge as the drag image.
  var ghost = c.cloneNode(true), r = c.getBoundingClientRect();
  ghost.querySelectorAll("[id]").forEach(function (n) { n.removeAttribute("id"); });
  ghost.removeAttribute("aria-labelledby");
  ghost.classList.add("bulk-ghost");
  ghost.style.width = r.width + "px";
  ghost.setAttribute("aria-hidden", "true");
  ghost.append(el("span", "bulk-badge", String(dragIds.length)));
  document.body.append(ghost);
  e.dataTransfer.setDragImage(ghost, e.clientX - r.left, e.clientY - r.top);
  setTimeout(function () { ghost.remove(); }, 0);
}

function onDragEnd() {
  dragIds = null;
  boardEl.querySelectorAll(".bulk-dragging").forEach(function (n) { n.classList.remove("bulk-dragging"); });
}

// A drop of a selected card: all of them, before drag.js's and
// display-move.js's single drops (document, capture).
function onDrop(e) {
  if (!dragIds) return;
  var types = e.dataTransfer && e.dataTransfer.types;
  if (!types || Array.prototype.indexOf.call(types, DRAG_TYPE) < 0) return;
  var lane = e.target.closest ? e.target.closest(".lane") : null;
  if (!lane || !boardEl.contains(lane) || dragIds.indexOf(e.dataTransfer.getData(DRAG_TYPE)) < 0) return;
  e.preventDefault();
  e.stopPropagation();
  boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
  var list = dragIds, d = getDisplay(), g = d.group, to = lane.dataset.groupKey, status = lane.dataset.status;
  onDragEnd();
  state.dragging = null;
  var changes = { status: status }, note = null;
  if (g !== "none" && to !== undefined) {
    if (g === "squad") note = "the squad can't be changed from the board";
    else if (g === "priority" || g === "owner") {
      if (to) changes[g] = to;
      else note = g === "owner" ? "a task always has an owner" : "a task always has a priority";
    } else if (g === "sprint") changes.sprint = to;
    else if (g === "label") {
      changes = function (t) {
        var from = groupKeyOf(t, "label"), c = { status: status };
        if (to) c.labels_add = [to];
        if (from && from !== to) c.labels_remove = [from];
        return c;
      };
    }
  }
  batchEdit(list, changes, { note: note });
}

// ------------------------------------------------------------ wiring

function bindBulk() {
  descEl = el("span", null, "Selected");
  descEl.id = "bulk-desc";
  descEl.hidden = true;
  document.body.append(descEl);
  document.addEventListener("keydown", onKey);
  document.addEventListener("keydown", onEscape, true);
  boardEl.addEventListener("keydown", onBoardKey, true);
  boardEl.addEventListener("click", onClick, true);
  boardEl.addEventListener("mousedown", onMouseDown, true);
  boardEl.addEventListener("dragstart", onDragStart);
  boardEl.addEventListener("dragend", onDragEnd);
  document.addEventListener("drop", onDrop, true);
  var spec = {
    act: "select", hint: "X",
    label: function (t) { return sel.has(t.id) ? "Deselect" : "Select"; },
    run: function (id) { toggleCard(id); }
  };
  cardAction(spec);
  moveAction(spec);
  quickGroup({
    // S/P/A: the selection, unless a card outside it has focus.
    pick: function (id) {
      if (!sel.size() || (id && !sel.has(id)) || (id && sel.size() === 1)) return null;
      var a = id ? cardOf(id) : firstSelectedCard();
      return a ? { anchor: a.dataset.id, ids: sel.list() } : null;
    },
    apply: function (list, kind, value) {
      var c = {};
      c[kind] = value;
      batchEdit(list, c);
    }
  });
}

feature({ name: "bulk-edit", order: 360, bind: bindBulk, render: render });
