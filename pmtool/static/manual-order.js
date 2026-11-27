// PM local board: manual order (the idea of Linear's). "Manual" is an Order
// by option in the display options (display.js, display-ui.js); with it on,
// cards keep the place the user gives them inside a lane:
//   - Alt+Up/Down moves the focused card one place, Alt+Shift+Up/Down to the
//     top or bottom of its lane (in swimlane rows, of its row's lane cell),
//     and says where it went ("Moved X to position 3 of 7 in Backlog");
//   - the Move menu gets "Move to top" and "Move to bottom" (the phone's way);
//   - manual-order-drag.js drags a card (or a bulk selection, keeping its
//     internal order) to a place in a lane, with an insertion line.
// The order is tasks.rank (pmtool/ranking.py), one sequence per project
// across statuses. A move is one POST /api/tasks/<project>/<slug>/rank:
// optimistic (the rank is worked out here as the server will), rolled back
// with the reason when refused, with undo.js's toast and Undo. The task's
// `updated` doesn't change, so its card is not rebuilt, only moved, and
// the poll that follows finds the same order (no flicker). task_rank events
// are quiet (no feed row, no refetch): onEvents applies their rank, and a
// rebalance (other tasks renumbered) refetches everything.
// With another order on, Alt+arrows and a drag inside a lane say "Switch to
// Manual order to arrange cards" (a drag says it once).
import { ALL, LANE_LABEL, api, boardEl, cssEscape, enc, errorText, eventKind, feature, findTask, refresh,
         showNotice, state, ui } from "/core.js";
import { COMPARE, NATURAL_DIR, ORDERS, getDisplay } from "/display.js";
import { DIR_LABEL, ORDER_LABEL } from "/display-ui.js";
import { announce, moveAction } from "/keys.js";
import { say, undoable } from "/undo.js";
import { getPref, setPref } from "/prefs.js";

export var HINT = "Switch to Manual order to arrange cards";
var HINT_KEY = "board.hint.manual-order"; // global pref (prefs.js): said once, in any browser
var STEP = 1024, seq = 0, mine = {}; // task id -> seq of its latest move

// "Manual" in the Order by select and the command menu.
ORDERS.push("manual");
NATURAL_DIR.manual = "asc";
ORDER_LABEL.manual = "Manual";
DIR_LABEL.manual = ["Top first", "Bottom first"];
COMPARE.manual = function (a, b) {
  return (Number(a.rank) || 0) - (Number(b.rank) || 0) ||
         String(a.created || "").localeCompare(String(b.created || ""));
};

// A move changes only its task's row, and is quiet: no feed row and no
// refetch; onEvents below applies the rank the event carries.
eventKind("task_rank", { task: true });
eventKind("task_rank", { quiet: true });

function name(t) { return t.title || t.slug || "Untitled task"; }
function rankOf(t) { return Number(t.rank) || 0; }
export function isManual() { return getDisplay().order === "manual"; }
function desc() { return getDisplay().dir === "desc"; }
// Ranks are per project: on "All projects" a lane mixes several sequences.
export function canArrange() { return !!state.project && state.project !== ALL; }

// ------------------------------------------------------------ hint

var hinted = false;
export function hintOnce() {
  hinted = hinted || getPref(HINT_KEY, false) === true;
  if (hinted) return;
  hinted = true;
  setPref(HINT_KEY, true);
  say(HINT);
}

// ------------------------------------------------------------ the lane on screen

export function cardOf(id) { return boardEl.querySelector('.card[data-id="' + cssEscape(id) + '"]'); }

// The tasks of a lane cell (a lane, or a row's lane) in screen order.
export function cellTasks(lane) {
  return Array.prototype.slice.call(lane.querySelectorAll(".card")).map(function (c) {
    return findTask(c.dataset.id);
  }).filter(Boolean);
}

// "position 3 of 7 in Backlog" for task `id` (after a render).
function where(id) {
  var c = cardOf(id), lane = c && c.closest(".lane");
  if (!lane) return "";
  var list = cellTasks(lane).map(function (t) { return t.id; });
  return " to position " + (list.indexOf(id) + 1) + " of " + list.length + " in " +
         (LANE_LABEL[lane.dataset.status] || lane.dataset.status);
}

// ------------------------------------------------------------ ranks

function sameProject(p) {
  return state.tasks.filter(function (t) { return t.project === p; }).sort(COMPARE.manual);
}

// The ranks `n` tasks get for `body` (as pmtool/ranking.py works them
// out), or null when the server will leave them where they are.
function guess(moving, body) {
  var ids = moving.map(function (t) { return t.id; });
  var rows = sameProject(moving[0].project).filter(function (t) { return ids.indexOf(t.id) < 0; });
  var lane = body.status || moving[0].status || "backlog", lo = null, hi = null, i;
  if (body.before || body.after) {
    var other = body.before || body.after;
    for (i = 0; i < rows.length && rows[i].slug !== other; i++) { /* find it */ }
    if (i === rows.length) return null;
    if (body.before) { lo = i > 0 ? rankOf(rows[i - 1]) : null; hi = rankOf(rows[i]); }
    else { lo = rankOf(rows[i]); hi = i + 1 < rows.length ? rankOf(rows[i + 1]) : null; }
  } else {
    var at = [];
    rows.forEach(function (t, j) { if ((t.status || "backlog") === lane) at.push(j); });
    if (!at.length) return null;
    i = body.top ? at[0] : at[at.length - 1];
    if (body.top) { lo = i > 0 ? rankOf(rows[i - 1]) : null; hi = rankOf(rows[i]); }
    else { lo = rankOf(rows[i]); hi = i + 1 < rows.length ? rankOf(rows[i + 1]) : null; }
  }
  var n = moving.length;
  if (lo === null && hi === null) { lo = 0; hi = (n + 1) * STEP; }
  else if (lo === null) lo = hi - (n + 1) * STEP;
  else if (hi === null) hi = lo + (n + 1) * STEP;
  return moving.map(function (t, k) { return lo + (hi - lo) * (k + 1) / (n + 1); });
}

function clearPending(t, fields) {
  var p = state.pending[t.id];
  if (!p) return;
  Object.keys(fields).forEach(function (k) { if (p[k] === fields[k]) delete p[k]; });
  if (!Object.keys(p).length) { delete state.pending[t.id]; delete state.pendingSeq[t.id]; }
}

function refocus(id) {
  var a = document.activeElement;
  if (a && a !== document.body) return;
  var n = boardEl.querySelector('.card-title[data-id="' + cssEscape(id) + '"]');
  if (n) n.focus({ preventScroll: true });
}

// POST one move: `moving` tasks (rank order) placed by `body` ({before|
// after: slug, top|bottom: true, status?}). Resolves to true when the
// server took it, false when it refused (the cards went back).
export function send(moving, body) {
  var first = moving[0], ranks = guess(moving, body), my = ++seq, set = {};
  var before = moving.map(function (t) { return { t: t, rank: t.rank, status: t.status }; });
  moving.forEach(function (t, k) {
    var f = {};
    if (ranks) f.rank = ranks[k];
    if (body.status && body.status !== t.status) f.status = body.status;
    set[t.id] = f;
    mine[t.id] = my;
    state.pending[t.id] = Object.assign(state.pending[t.id] || {}, f);
    Object.assign(t, f);
  });
  ui.render();
  refocus(first.id);
  var req = Object.assign({}, body);
  if (moving.length > 1) req.group = moving.slice(1).map(function (t) { return t.slug; });
  return api("POST", "/api/tasks/" + enc(first.project) + "/" + enc(first.slug) + "/rank", req).then(function (res) {
    (res && res.tasks || []).forEach(function (after) {
      var t = findTask(after.id);
      if (!t || mine[t.id] !== my) return;
      clearPending(t, set[t.id] || {});
      Object.assign(t, after);
    });
    if (res && res.rebalanced) refresh().catch(function () { /* the next poll */ });
    ui.render();
    refocus(first.id);
    return true;
  }, function (err) {
    before.forEach(function (b) {
      var t = findTask(b.t.id), f = set[b.t.id] || {};
      if (!t || mine[t.id] !== my) return;
      clearPending(t, f);
      if ("rank" in f && t.rank === f.rank) t.rank = b.rank;
      if ("status" in f && t.status === f.status) t.status = b.status;
    });
    ui.render();
    refocus(first.id);
    var msg = errorText("Couldn't move " + name(first) + ": ", err);
    showNotice(msg);
    say(msg, first.id);
    return false;
  });
}

// ------------------------------------------------------------ placing

// Move `moving` (tasks, any order) to `index` among the other cards of lane
// cell `lane` (screen order); `status`: the lane's. Says where they went,
// with Undo. Resolves when done (nothing to do: no request).
export function placeAt(moving, lane, index) {
  moving = moving.slice().sort(COMPARE.manual);
  var ids = moving.map(function (t) { return t.id; });
  var status = lane.dataset.status;
  var cell = cellTasks(lane).filter(function (t) { return ids.indexOf(t.id) < 0; });
  var above = cell[index - 1] || null, below = cell[index] || null, body;
  if (!above && !below) body = { top: true };
  else if (!desc()) body = above ? { after: above.slug } : { before: below.slug };
  else body = above ? { before: above.slug } : { after: below.slug };
  var moves = moving.some(function (t) { return (t.status || "backlog") !== status; });
  if (moves) body.status = status;
  else if (unchanged(lane, ids, index)) {
    announce(moving.length > 1 ? "The tasks are already there" : name(moving[0]) + " is already there");
    return Promise.resolve(false);
  }
  var undo = moving.map(function (t) { return restoreOf(t); });
  return send(moving, body).then(function (ok) {
    if (!ok) return false;
    undo.forEach(function (r) { var t = findTask(r.id); r.rank = t && t.rank; });
    var msg = (moving.length > 1 ? "Moved " + moving.length + " tasks" : "Moved " + name(moving[0])) + where(moving[0].id);
    undoable(msg, function () { return putBack(undo); }, moving[0].id);
    return true;
  });
}

// Whether the cards `ids` (rank order) already sit, together, at `index`
// of the cell's other cards.
function unchanged(lane, ids, index) {
  var all = cellTasks(lane).map(function (t) { return t.id; });
  var others = all.filter(function (id) { return ids.indexOf(id) < 0; });
  var shown = desc() ? ids.slice().reverse() : ids;
  return JSON.stringify(others.slice(0, index).concat(shown, others.slice(index))) === JSON.stringify(all);
}

// ------------------------------------------------------------ undo

// What puts `t` back: its status and its neighbour in the project's order.
function restoreOf(t) {
  var rows = sameProject(t.project), i = rows.indexOf(t);
  return { id: t.id, status: t.status, pred: i > 0 ? rows[i - 1].slug : null,
           succ: i + 1 < rows.length ? rows[i + 1].slug : null, title: name(t) };
}

function putBack(list) {
  var moved = list.map(function (r) { return findTask(r.id); });
  if (moved.some(function (t) { return !t; })) {
    say("Can't undo: " + list[0].title + " isn't on this board any more");
    return Promise.resolve();
  }
  var since = moved.filter(function (t, k) { return t.rank !== list[k].rank; })[0];
  if (since) { say("Can't undo: " + name(since) + " was moved again since", since.id); return Promise.resolve(); }
  // Each after its old predecessor, first the one that came first.
  var chain = Promise.resolve(true);
  list.forEach(function (r) {
    chain = chain.then(function (ok) {
      if (!ok) return false;
      var t = findTask(r.id), body = r.pred ? { after: r.pred } : r.succ ? { before: r.succ } : { top: true };
      if (r.status !== t.status) body.status = r.status;
      return send([t], body);
    });
  });
  return chain.then(function (ok) {
    if (ok) say("Moved " + (list.length > 1 ? list.length + " tasks" : list[0].title) + " back" + where(list[0].id), list[0].id);
  });
}

// ------------------------------------------------------------ keys and menu

// Alt+Up/Down: one place; with Shift: the top or bottom of the cell.
function onKey(e) {
  var c = e.target, k = e.key;
  if (!e.altKey || e.ctrlKey || e.metaKey || (k !== "ArrowUp" && k !== "ArrowDown")) return;
  if (!c.classList || !c.classList.contains("card-title")) return;
  e.preventDefault();
  e.stopPropagation();
  if (!isManual()) { announce(HINT); return; }
  if (!canArrange()) { announce("Pick a project to arrange its cards"); return; }
  var t = findTask(c.dataset.id), lane = c.closest(".lane");
  if (!t || !lane) return;
  var list = cellTasks(lane), at = list.indexOf(t), up = k === "ArrowUp", n = list.length;
  var to = e.shiftKey ? (up ? 0 : n - 1) : Math.max(0, Math.min(n - 1, at + (up ? -1 : 1)));
  if (to === at) {
    announce(name(t) + " is already at the " + (up ? "top" : "bottom") + " of " + (LANE_LABEL[lane.dataset.status] || ""));
    return;
  }
  placeAt([t], lane, to);
}

function laneEnd(id, top) {
  var t = findTask(id), c = cardOf(id), lane = c && c.closest(".lane");
  if (t && lane) placeAt([t], lane, top ? 0 : cellTasks(lane).length - 1);
}

function endAction(top) {
  return {
    act: top ? "rank-top" : "rank-bottom", hint: top ? "Alt+Shift+Up" : "Alt+Shift+Down",
    label: function () { return top ? "Move to top" : "Move to bottom"; },
    when: function (t) {
      var c = isManual() && canArrange() ? cardOf(t.id) : null, lane = c && c.closest(".lane");
      if (!lane) return false;
      var list = cellTasks(lane);
      return list.length > 1 && list[top ? 0 : list.length - 1] !== t;
    },
    run: function (id) { laneEnd(id, top); }
  };
}

// ------------------------------------------------------------ events

function onEvents(events) {
  var changed = false, all = false;
  (events || []).forEach(function (e) {
    if (e.kind !== "task_rank" || !e.data) return;
    if (e.data.rebalanced) all = true;
    var t = e.task_id && findTask(e.task_id);
    if (!t || (state.pending[t.id] && "rank" in state.pending[t.id])) return;
    if (typeof e.data.rank === "number" && t.rank !== e.data.rank) { t.rank = e.data.rank; changed = true; }
  });
  if (all) refresh().catch(function () { /* the next poll */ });
  else if (changed && isManual()) ui.render();
}

function bindManualOrder() {
  boardEl.addEventListener("keydown", onKey);
  moveAction(endAction(true));
  moveAction(endAction(false));
}

feature({ name: "manual-order", order: 390, bind: bindManualOrder, onEvents: onEvents });
