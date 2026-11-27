// PM local board: moving cards without dragging (WCAG 2.2 SC 2.5.7).
//   - a "Move" button on each card opens a menu of the other lanes;
//   - arrow keys walk the cards (their title buttons), Shift+Left/Right
//     moves the focused card;
//   - a roving tabindex: only one card's title and Move button are in the
//     Tab order (the last focused card, else the first card), so Tab stops
//     don't grow with the number of cards;
//   - the "Skip to In progress" link focuses that lane's first card;
//   - `?` opens the shortcuts dialog;
//   - a role="status" announcer confirms each move or its rollback.
// Moves go through detail.js's optimistic edit(). The board re-renders on
// every poll, so the menu lives outside the board (at the end of <body>) and
// re-anchors to the new Move button, and focus is put back by task id.
// An accepted move is reported to ui.edited (undo.js: the toast and Undo).
// filter.js owns `/` and Esc in the search box; this module handles neither.
import {
  $, LANES, LANE_LABEL, boardEl, cssEscape, el, feature, findTask, state, ui
} from "/core.js";
import { edit } from "/detail.js";

var menu = $("move-menu"), live = $("announcer"), help = $("shortcuts");
var open = null;      // {id, button} while the Move menu is open
var lastFocus = null; // {id, move} for the card title or Move button that had focus
var rove = null;      // id of the card whose title and Move button are tabbable
var helpReturn = null;
// More Move-menu items from other features (bulk-edit.js's Select), after
// the lanes: moveAction({ act, label(t), run(id), when?(t) }).
var EXTRA = [];
export function moveAction(spec) { EXTRA.push(spec); }

function name(t) { return t.title || t.slug || "Untitled task"; }
function laneOf(t) { return t.status || "backlog"; }
function laneIndex(status) {
  for (var i = 0; i < LANES.length; i++) if (LANES[i][0] === status) return i;
  return -1;
}

export function typing(t) {
  if (!t || !t.tagName) return false;
  return /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
}

// ------------------------------------------------------------ announcer

var liveTimer = null;
export function announce(msg) {
  // Clear first so the same sentence twice is still announced.
  live.textContent = "";
  if (liveTimer) clearTimeout(liveTimer);
  liveTimer = setTimeout(function () { live.textContent = msg; }, 60);
}

// ------------------------------------------------------------ moving

function nodeFor(id, move) {
  var sel = move ? '.move[data-move="' + cssEscape(id) + '"]'
                 : '.card-title[data-id="' + cssEscape(id) + '"]';
  return boardEl.querySelector(sel);
}

function focusTask(id, move) {
  var n = nodeFor(id, move);
  if (!n) return false;
  n.focus({ preventScroll: true });
  n.scrollIntoView({ block: "nearest", inline: "nearest" });
  return true;
}

// Move a task to another lane; `move` keeps focus on its Move button
// instead of the card. Resolves after the server answered (or rolled back).
export function moveTask(id, status, move) {
  var t = findTask(id);
  if (!t || laneOf(t) === status) return Promise.resolve();
  var title = name(t), to = LANE_LABEL[status] || status, from = laneOf(t);
  // edit()'s error text, minus the prefix that names the field and task.
  var prefix = "Couldn't update status of “" + (t.title || t.slug) + "”: ";
  var done = edit(id, { status: status });
  focusTask(id, move);
  return done.then(function () {
    var err = state.errors[id];
    if (err) announce("Couldn't move " + title + ": " + (err.indexOf(prefix) === 0 ? err.slice(prefix.length) : err));
    else {
      announce("Moved " + title + " to " + to);
      if (ui.edited) ui.edited(id, { status: from }, { status: status }, true); // undo.js
    }
  });
}

// ------------------------------------------------------------ Move menu

// The card's Move button (board.js appends it to the card's meta row).
export function moveButton(t) {
  var b = el("button", "move", "Move");
  b.type = "button";
  b.draggable = false;
  b.tabIndex = -1; // roving: see applyRoving()
  b.dataset.move = t.id;
  b.setAttribute("aria-label", "Move " + name(t));
  b.setAttribute("aria-haspopup", "menu");
  b.setAttribute("aria-controls", "move-menu");
  b.setAttribute("aria-expanded", open && open.id === t.id ? "true" : "false");
  // Clicks (and Enter/Space, which click) must not reach the card, which
  // opens the detail sheet on click.
  b.addEventListener("click", function (e) {
    e.stopPropagation();
    if (open && open.id === t.id) closeMenu(true);
    else openMenu(t.id, b, false);
  });
  b.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    e.stopPropagation();
    openMenu(t.id, b, e.key === "ArrowUp");
  });
  return b;
}

function items() {
  return Array.prototype.slice.call(menu.querySelectorAll('[role="menuitem"]'));
}

function fill(t) {
  var cur = laneOf(t);
  menu.dataset.status = cur;
  menu.setAttribute("aria-label", "Move " + name(t) + " to");
  var head = el("div", "move-head", "Move to");
  head.setAttribute("aria-hidden", "true");
  var list = LANES.filter(function (l) { return l[0] !== cur; }).map(function (l) {
    var b = el("button", "move-item", l[1]);
    b.type = "button";
    b.tabIndex = -1;
    b.dataset.status = l[0];
    b.setAttribute("role", "menuitem");
    return b;
  });
  EXTRA.forEach(function (x) {
    if (x.when && !x.when(t)) return;
    var b = el("button", "move-item move-extra", x.label(t));
    b.type = "button";
    b.tabIndex = -1;
    b.dataset.act = x.act;
    b.setAttribute("role", "menuitem");
    list.push(b);
  });
  menu.replaceChildren.apply(menu, [head].concat(list));
}

// Fixed position under the button (above it if there's no room), inside the
// viewport.
function place() {
  if (!open) return;
  var r = open.button.getBoundingClientRect();
  var w = menu.offsetWidth, h = menu.offsetHeight, gap = 4, pad = 8;
  var top = r.bottom + gap;
  if (top + h > window.innerHeight - pad && r.top - gap - h >= pad) top = r.top - gap - h;
  var left = Math.min(r.right - w, window.innerWidth - w - pad);
  menu.style.top = Math.max(pad, top) + "px";
  menu.style.left = Math.max(pad, left) + "px";
}

function openMenu(id, button, last) {
  var t = findTask(id);
  if (open) closeMenu(false);
  if (!t) return;
  open = { id: id, button: button };
  fill(t);
  menu.hidden = false;
  button.setAttribute("aria-expanded", "true");
  place();
  var list = items();
  if (list.length) list[last ? list.length - 1 : 0].focus({ preventScroll: true });
}

// The current Move button of the open menu's task (a render replaces it).
function anchor() {
  if (!open) return null;
  if (!open.button.isConnected) {
    var b = nodeFor(open.id, true);
    if (!b) return null;
    open.button = b;
  }
  return open.button;
}

function closeMenu(refocus) {
  if (!open) return;
  var b = anchor();
  menu.hidden = true;
  menu.replaceChildren();
  open = null;
  if (b) {
    b.setAttribute("aria-expanded", "false");
    if (refocus) b.focus({ preventScroll: true });
  }
}

function choose(b) {
  var id = open.id, act = b.dataset.act;
  closeMenu(!!act);
  if (!act) { moveTask(id, b.dataset.status, true); return; }
  EXTRA.forEach(function (x) { if (x.act === act) x.run(id); });
}

function onMenuKey(e) {
  var list = items(), i = list.indexOf(document.activeElement), k = e.key, n = list.length;
  if (k === "ArrowDown") list[(i + 1) % n].focus();
  else if (k === "ArrowUp") list[(i - 1 + n) % n].focus();
  else if (k === "Home") list[0].focus();
  else if (k === "End") list[n - 1].focus();
  else if (k === "Enter" || k === " ") { if (i >= 0) choose(list[i]); }
  else if (k === "Escape" || k === "Tab") closeMenu(true);
  else if (k.length === 1 && /\S/.test(k) && !e.ctrlKey && !e.metaKey && !e.altKey) {
    // Type-ahead: the next lane whose name starts with that letter.
    for (var j = 1; j <= n; j++) {
      var b = list[(i + j) % n];
      if (b.textContent.charAt(0).toLowerCase() === k.toLowerCase()) { b.focus(); break; }
    }
  } else return;
  e.preventDefault();
  e.stopPropagation();
}

// ------------------------------------------------------------ board keys

function cardsIn(lane) { return Array.prototype.slice.call(lane.querySelectorAll(".card-title")); }

// Roving tabindex: tabindex 0 on one card's title and Move button, -1 on
// every other card's. board.js renders them all at -1.
function applyRoving() {
  var t = (rove && nodeFor(rove, false)) || boardEl.querySelector(".card-title");
  boardEl.querySelectorAll('.card-title[tabindex="0"], .move[tabindex="0"]').forEach(function (n) {
    if (!t || !t.closest(".card").contains(n)) n.tabIndex = -1;
  });
  if (!t) return;
  t.tabIndex = 0;
  var m = t.closest(".card").querySelector(".move");
  if (m) m.tabIndex = 0;
}

function skipToDoing(e) {
  e.preventDefault();
  var lane = boardEl.querySelector('.lane[data-status="in_progress"]');
  if (!lane) return;
  var t = lane.querySelector(".card-title");
  if (t) { rove = t.dataset.id; applyRoving(); }
  (t || lane).focus();
}

function onBoardKey(e) {
  var c = e.target, k = e.key;
  if (!c.classList || !c.classList.contains("card-title") || e.altKey || e.ctrlKey || e.metaKey) return;
  var horiz = k === "ArrowLeft" || k === "ArrowRight";
  if (!horiz && k !== "ArrowUp" && k !== "ArrowDown") return;
  if (e.shiftKey && !horiz) return;
  e.preventDefault();
  var dir = k === "ArrowLeft" || k === "ArrowUp" ? -1 : 1;
  var t = findTask(c.dataset.id);
  if (e.shiftKey) {
    var j = t ? laneIndex(laneOf(t)) + dir : -1;
    if (t && j >= 0 && j < LANES.length) moveTask(t.id, LANES[j][0], false);
    return;
  }
  var lane = c.closest(".lane"), mine = cardsIn(lane), at = mine.indexOf(c), next = null;
  if (!horiz) next = mine[at + dir];
  else {
    var lanes = Array.prototype.slice.call(boardEl.querySelectorAll(".lane"));
    for (var i = lanes.indexOf(lane) + dir; i >= 0 && i < lanes.length && !next; i += dir) {
      var cards = cardsIn(lanes[i]);
      if (cards.length) next = cards[Math.min(at, cards.length - 1)];
    }
  }
  if (next) {
    next.focus({ preventScroll: true });
    next.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

// ------------------------------------------------------------ re-render

function track(e) {
  var n = e.target;
  if (menu.contains(n)) return;
  if (!boardEl.contains(n) || !n.classList) { lastFocus = null; return; }
  if (n.classList.contains("card-title")) lastFocus = { id: n.dataset.id, move: false };
  else if (n.classList.contains("move")) lastFocus = { id: n.dataset.move, move: true };
  else { lastFocus = null; return; }
  if (rove !== lastFocus.id) { rove = lastFocus.id; applyRoving(); }
}

// After every board render (a MutationObserver on #board): re-anchor the
// open menu, pick the tabbable card, and put focus back on the same task's
// card title or Move button.
function afterRender() {
  applyRoving();
  if (open) {
    var b = anchor(), t = findTask(open.id);
    if (!b || !t) closeMenu(false);
    else {
      b.setAttribute("aria-expanded", "true");
      if (laneOf(t) !== menu.dataset.status) {
        var was = document.activeElement && document.activeElement.dataset.status;
        fill(t);
        var list = items(), keep = list.filter(function (x) { return x.dataset.status === was; })[0];
        if (menu.contains(document.activeElement) || !document.activeElement || document.activeElement === document.body) {
          (keep || list[0]).focus({ preventScroll: true });
        }
      }
      place();
    }
  }
  var a = document.activeElement;
  if (lastFocus && (!a || a === document.body)) {
    var n = nodeFor(lastFocus.id, lastFocus.move);
    if (n) n.focus({ preventScroll: true });
  }
}

// ------------------------------------------------------------ shortcuts

export function showHelp() {
  helpReturn = { node: document.activeElement, focus: lastFocus };
  help.showModal();
}

function onHelpClosed() {
  var r = helpReturn;
  helpReturn = null;
  if (!r) return;
  if (r.node && r.node.isConnected && r.node !== document.body) r.node.focus({ preventScroll: true });
  else if (r.focus) { lastFocus = r.focus; afterRender(); }
}

export function bindKeys() {
  $("skip-board").addEventListener("click", skipToDoing);
  boardEl.addEventListener("keydown", onBoardKey);
  menu.addEventListener("keydown", onMenuKey);
  menu.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest('[role="menuitem"]') : null;
    if (b && open) choose(b);
  });
  // Focus leaving the menu (e.g. `/` to search) closes it.
  menu.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !menu.contains(to) && to !== open.button) closeMenu(false);
  });
  document.addEventListener("pointerdown", function (e) {
    // A click on empty space leaves focus on <body>: nothing to restore.
    if (!e.target.closest || !e.target.closest(".card, .move-menu")) lastFocus = null;
    // A click or tap outside the menu closes it (its own button toggles it).
    if (!open || menu.contains(e.target) || open.button.contains(e.target)) return;
    closeMenu(false);
  }, true);
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true); // lanes scroll on their own
  // Focus on a node that a render removes goes to <body>; afterRender()
  // puts it back on the same task's node.
  document.addEventListener("focusin", track);
  if (window.MutationObserver) new MutationObserver(afterRender).observe(boardEl, { childList: true });

  // `?` opens the shortcuts dialog, unless the user is typing, a dialog is
  // already open or the Move menu is.
  document.addEventListener("keydown", function (e) {
    if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || e.isComposing) return;
    if (typing(e.target) || typing(document.activeElement) || open) return;
    if (document.querySelector("dialog[open]")) return;
    e.preventDefault();
    showHelp();
  });
  $("shortcuts-close").addEventListener("click", function () { help.close(); });
  help.addEventListener("click", function (e) { if (e.target === help) help.close(); });
  help.addEventListener("close", onHelpClosed);
}

feature({ name: "keys", order: 80, bind: bindKeys });
