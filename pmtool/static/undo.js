// PM local board: undo for edits made on the board, and its toast.
//   - boardEdit(id, fields): an edit from the board (quick.js's pickers)
//     through detail.js's optimistic edit(); it says what changed, or why
//     the server refused it and the card went back;
//   - edited(id, before, after, quiet): registered as ui.edited, so keys.js
//     (Move menu, Shift+arrows) and drag.js (drops) report the moves the
//     server accepted;
//   - every accepted edit goes on a stack and the toast says what changed,
//     with an Undo button; Undo or Ctrl/Cmd+Z (not while typing in a field
//     or with a dialog open) writes the previous values back through the
//     same edit(). If the task changed again since (a worker, the PM or
//     another tab), it says so and leaves the task alone.
// The toast sits outside the board, so polls don't touch it; it hides after
// TOAST_MS unless the pointer or focus is on it. Messages also go to the
// announcer (keys.js), so the toast itself is not a live region.
import { $, LANE_LABEL, boardEl, cssEscape, feature, findTask, state, ui } from "/core.js";
import { edit } from "/detail.js";
import { announce, typing } from "/keys.js";

var toastEl = $("undo-toast"), textEl = $("undo-text"), btn = $("undo-btn");
var stack = [], MAX = 20, TOAST_MS = 10000;
var timer = null, hovered = false, lastId = null;

function name(t) { return t.title || t.slug || "Untitled task"; }
function shown(k, v) { return k === "status" ? (LANE_LABEL[v || "backlog"] || v) : v; }

// "Moved X to Review", "Changed priority of X to P0", "Assigned X to you",
// with "back" for an undo.
export function describe(title, fields, back) {
  var b = back ? " back" : "";
  return Object.keys(fields).map(function (k) {
    var v = shown(k, fields[k]);
    if (k === "status") return "Moved " + title + b + " to " + v;
    if (k === "owner") return "Assigned " + title + b + " to " + v;
    return "Changed " + k + " of " + title + b + " to " + v;
  }).join("; ");
}

// edit()'s error text, minus the prefix that names the fields and task.
function reason(t, fields) {
  var err = state.errors[t.id] || "";
  var prefix = "Couldn't update " + Object.keys(fields).join(", ") + " of “" + (t.title || t.slug) + "”: ";
  return err.indexOf(prefix) === 0 ? err.slice(prefix.length) : err;
}

// ------------------------------------------------------------ toast

function titleNode(id) {
  return id ? boardEl.querySelector('.card-title[data-id="' + cssEscape(id) + '"]') : null;
}

// Before a focused button in the toast hides: focus the task's card instead
// of dropping it to <body>.
function keepFocus(id) {
  if (!toastEl.contains(document.activeElement)) return;
  var n = titleNode(id);
  if (n) n.focus({ preventScroll: true });
  else $("undo-close").focus();
}

function arm() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(function () {
    if (hovered || toastEl.contains(document.activeElement)) arm();
    else hide();
  }, TOAST_MS);
}

function hide() {
  if (timer) clearTimeout(timer);
  timer = null;
  if (toastEl.contains(document.activeElement)) {
    var n = titleNode(lastId);
    if (n) n.focus({ preventScroll: true });
  }
  toastEl.hidden = true;
}

function toast(msg, canUndo, id) {
  lastId = id || lastId;
  if (!canUndo) keepFocus(lastId);
  textEl.textContent = msg;
  btn.hidden = !canUndo;
  toastEl.hidden = false;
  arm();
}

// A message in the toast (no Undo) and for screen readers.
export function say(msg, id) {
  toast(msg, false, id);
  announce(msg);
}

// ------------------------------------------------------------ the stack

export function edited(id, before, after, quiet) {
  var t = findTask(id);
  if (!t) return;
  var msg = describe(name(t), after, false);
  // Only values the API takes back (strings) can be undone.
  var ok = Object.keys(before).every(function (k) { return typeof before[k] === "string"; });
  if (ok) {
    stack.push({ id: id, title: name(t), before: before, after: after });
    if (stack.length > MAX) stack.shift();
  }
  toast(msg, ok, id);
  if (!quiet) announce(msg);
}

// Another feature's undoable change (bulk-edit.js's batches): `msg` goes to
// the toast, with Undo, and to the announcer; Undo or Ctrl/Cmd+Z calls
// run(), which puts it back and says how that went (a promise).
export function undoable(msg, run, id) {
  stack.push({ run: run, id: id || null });
  if (stack.length > MAX) stack.shift();
  toast(msg, true, id);
  announce(msg);
}

export function boardEdit(id, fields) {
  var t = findTask(id);
  if (!t) return Promise.resolve();
  var before = {}, changed = {};
  Object.keys(fields).forEach(function (k) {
    if (t[k] !== fields[k]) { before[k] = t[k]; changed[k] = fields[k]; }
  });
  if (!Object.keys(changed).length) {
    var k = Object.keys(fields)[0];
    announce(name(t) + " already has " + k + " " + shown(k, fields[k]));
    return Promise.resolve();
  }
  return edit(id, changed).then(function () {
    if (state.errors[id]) {
      var what = Object.keys(changed).join(" and ");
      say("Couldn't change " + what + " of " + name(t) + ": " + reason(t, changed), id);
    } else edited(id, before, changed);
  });
}

export function undo() {
  var e = stack.pop();
  if (!e) { say("Nothing to undo"); return Promise.resolve(); }
  if (e.run) { keepFocus(e.id); return Promise.resolve(e.run()); }
  var t = findTask(e.id);
  if (!t) { say("Can't undo: " + e.title + " isn't on this board any more"); return Promise.resolve(); }
  var since = Object.keys(e.after).filter(function (k) { return t[k] !== e.after[k]; });
  if (since.length) {
    var k = since[0];
    say("Can't undo: " + name(t) + " changed since (" + k + " is now " + shown(k, t[k]) + ")", e.id);
    return Promise.resolve();
  }
  keepFocus(e.id);
  return edit(e.id, e.before).then(function () {
    var cur = findTask(e.id) || t;
    if (state.errors[e.id]) say("Couldn't undo: " + reason(cur, e.before), e.id);
    else say(describe(name(cur), e.before, true), e.id);
  });
}

// ------------------------------------------------------------ wiring

export function bindUndo() {
  ui.edited = edited;
  btn.addEventListener("click", function () { undo(); });
  $("undo-close").addEventListener("click", hide);
  toastEl.addEventListener("pointerenter", function () { hovered = true; });
  toastEl.addEventListener("pointerleave", function () { hovered = false; });
  toastEl.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); hide(); }
  });
  // Ctrl+Z, or Cmd+Z on a Mac: not in a text field (its own undo), and not
  // with a dialog open (the detail sheet's edits aren't on this stack).
  document.addEventListener("keydown", function (e) {
    if ((e.key !== "z" && e.key !== "Z") || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return;
    if (e.defaultPrevented || e.isComposing || typing(e.target) || typing(document.activeElement)) return;
    if (document.querySelector("dialog[open]")) return;
    e.preventDefault();
    undo();
  });
}

feature({ name: "undo", order: 120, bind: bindUndo });
