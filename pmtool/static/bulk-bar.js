// PM local board: the selection bar (board-bulk-edit). While cards are
// selected (bulk-edit.js) a bar at the bottom of the window says "N
// selected" and offers Move to…, Priority…, Owner…, Sprint…, Labels… and
// Clear; each opens a small menu above its button (a bottom sheet on a
// phone) whose pick goes to every selected task (bulk-write.js). A batch
// that needs a second look asks inline in the bar ("Move 12 tasks to
// Backlog? 3 have a worker running."), never in a modal. The command menu
// gets the same actions, plus "Select all in lane" and "Clear selection".
// The bar and its menu live outside #board, so polls leave them alone; the
// menu's checked values follow the tasks after each render.
import {
  LANES, OWNERS, PRIORITIES, boardEl, cssEscape, el, feature, findTask, state
} from "/core.js";
import { registerCommand } from "/cmdk.js";
import { sprintLabel } from "/sprint-label.js";
import { announce } from "/keys.js";
import { cleanLabel, knownLabels, labelsOf } from "/labels.js";
import { count, selectedText } from "/bulk-model.js";
import { batchEdit, setConfirm } from "/bulk-write.js";
import { sprintMenuNodes } from "/bulk-sprint-menu.js";
import {
  clearSelection, onSelection, selectLane, selectedIds, selectionSize
} from "/bulk-edit.js";

var PHONE = "(max-width: 640px)";
var bar, countEl, actionsEl, confirmEl, confirmText, confirmOk, menu, buttons = {};
var open = null;     // {kind, button, sig} while a menu is open
var asking = null;   // {done, back} while the bar asks to confirm
var MAC = /Mac|iPhone|iPad/.test(navigator.platform || "");

var ACTIONS = [["status", "Move to…"], ["priority", "Priority…"], ["owner", "Owner…"],
               ["sprint", "Sprint…"], ["labels", "Labels…"]];
var HEADS = { status: "Move", priority: "Priority", owner: "Owner", sprint: "Sprint", labels: "Labels" };

function tasks() { return selectedIds().map(findTask).filter(Boolean); }
function phone() { return !!window.matchMedia && window.matchMedia(PHONE).matches; }
function openSprints() { return state.sprints.filter(function (s) { return s.status !== "closed"; }); }

// The values a menu offers: [[value, label]].
function values(kind) {
  if (kind === "status") return LANES.map(function (l) { return [l[0], l[1]]; });
  if (kind === "priority") return PRIORITIES.map(function (p) { return [p, p]; });
  if (kind === "owner") return OWNERS.map(function (o) { return [o, o]; });
  if (kind === "sprint") {
    return [["", "No sprint"]].concat(openSprints().map(function (s) {
      return [s.name, s.name + (s.status === "active" ? " (active)" : "")];
    }));
  }
  return [];
}

// The value every selected task has, or null when they differ.
function common(kind, list) {
  var vs = list.map(function (t) { return kind === "status" ? t.status || "backlog" : kind === "sprint" ? t.sprint || "" : t[kind]; });
  return vs.length && vs.every(function (v) { return v === vs[0]; }) ? vs[0] : null;
}

// ------------------------------------------------------------ the bar

function build() {
  bar = el("section", "bulk-bar");
  bar.id = "bulk-bar";
  bar.hidden = true;
  bar.setAttribute("aria-label", "Selected tasks");
  countEl = el("span", "bulk-count", "");
  actionsEl = el("div", "bulk-actions");
  ACTIONS.forEach(function (a) {
    var b = el("button", "bulk-act", a[1]);
    b.type = "button";
    b.dataset.kind = a[0];
    b.setAttribute("aria-haspopup", a[0] === "labels" ? "dialog" : "menu");
    b.setAttribute("aria-expanded", "false");
    b.setAttribute("aria-controls", "bulk-menu");
    b.addEventListener("click", function () {
      if (open && open.kind === a[0]) closeMenu(true); else openMenu(a[0], b);
    });
    buttons[a[0]] = b;
    actionsEl.append(b);
  });
  var clear = el("button", "bulk-clear", "Clear");
  clear.type = "button";
  clear.setAttribute("aria-keyshortcuts", "Escape");
  clear.addEventListener("click", function () { refocusBoard(); clearSelection(); });
  actionsEl.append(clear);
  confirmEl = el("div", "bulk-confirm");
  confirmEl.hidden = true;
  confirmEl.setAttribute("role", "group");
  confirmText = el("span", "bulk-confirm-text");
  confirmText.id = "bulk-confirm-text";
  confirmEl.setAttribute("aria-labelledby", confirmText.id);
  confirmOk = el("button", "bulk-ok", "Move");
  confirmOk.type = "button";
  var no = el("button", "bulk-no", "Cancel");
  no.type = "button";
  confirmOk.addEventListener("click", function () { answer(true); });
  no.addEventListener("click", function () { answer(false); });
  confirmEl.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); answer(false); }
  });
  confirmEl.append(confirmText, no, confirmOk); // confirming action last
  bar.append(countEl, actionsEl, confirmEl);
  menu = el("div", "move-menu bulk-menu");
  menu.id = "bulk-menu";
  menu.hidden = true;
  document.body.append(bar, menu);
  if (window.ResizeObserver) {
    new ResizeObserver(function () {
      document.documentElement.style.setProperty("--bulk-h", Math.ceil(bar.getBoundingClientRect().height) + "px");
    }).observe(bar);
  }
}

// Focus back on a selected card (or the board) before the bar hides.
function refocusBoard() {
  if (!bar.contains(document.activeElement) && !menu.contains(document.activeElement)) return;
  var id = selectedIds()[0];
  var n = id && boardEl.querySelector('.card-title[data-id="' + cssEscape(id) + '"]');
  if (n) n.focus({ preventScroll: true });
}

function update(n) {
  if (!n) {
    if (asking) answer(false);
    closeMenu(false);
    refocusBoard();
  }
  bar.hidden = !n;
  var text = selectedText(n);
  if (countEl.textContent !== text) countEl.textContent = text;
  buttons.sprint.hidden = !state.sprints.length;
  if (open) refill();
}

// ------------------------------------------------------------ confirming

function ask(text, okLabel, done) {
  if (asking) answer(false);
  closeMenu(false);
  var a = document.activeElement;
  asking = { done: done, back: a && a !== document.body ? a : null };
  confirmText.textContent = text;
  confirmOk.textContent = okLabel;
  actionsEl.hidden = true;
  confirmEl.hidden = false;
  bar.hidden = false;
  confirmOk.focus({ preventScroll: true });
  announce(text);
}

function answer(yes) {
  var a = asking;
  if (!a) return;
  asking = null;
  confirmEl.hidden = true;
  actionsEl.hidden = false;
  if (a.back && a.back.isConnected) a.back.focus({ preventScroll: true });
  else if (bar.contains(document.activeElement)) refocusBoard();
  a.done(yes);
}

// ------------------------------------------------------------ menus

function items() { return Array.prototype.slice.call(menu.querySelectorAll("[role^=menuitem]")); }

function sigOf(kind) {
  var list = tasks();
  return kind + "|" + list.length + "|" + (kind === "labels"
    ? JSON.stringify(list.map(labelsOf)) + JSON.stringify(knownLabels(state.tasks))
    : String(common(kind, list)) + JSON.stringify(values(kind)));
}

function item(label, value, checked, role) {
  var b = el("button", "move-item quick-item");
  b.type = "button";
  b.tabIndex = -1;
  b.setAttribute("role", role || "menuitemradio");
  b.setAttribute("aria-checked", checked);
  var c = el("span", "quick-check", "✓");
  c.setAttribute("aria-hidden", "true");
  b.append(c, el("span", "quick-label", label));
  b.dataset.value = value;
  return b;
}

function fill(kind) {
  var list = tasks();
  var of = kind === "status" ? "Move " + count(list.length) + " to" : HEADS[kind] + " of " + count(list.length);
  var head = el("div", "move-head", of);
  head.setAttribute("aria-hidden", "true");
  menu.dataset.kind = kind;
  if (kind === "labels") return fillLabels(list, of, head);
  menu.setAttribute("role", "menu");
  menu.removeAttribute("aria-modal");
  menu.setAttribute("aria-label", of);
  var cur = common(kind, list);
  function one(label, value) { return item(label, value, value === cur ? "true" : "false"); }
  // Sprint…: grouped by milestone as the Sprint pickers are.
  menu.replaceChildren.apply(menu, [head].concat(kind === "sprint" ? sprintMenuNodes(values(kind), one)
    : values(kind).map(function (v) { return one(v[1], v[0]); })));
}

// Labels: one check box per known label (checked: all have it, mixed: some),
// and a box to add a new one. A pick adds it to (or removes it from) all.
function fillLabels(list, of, head) {
  menu.setAttribute("role", "dialog");
  menu.setAttribute("aria-label", of);
  var names = knownLabels(state.tasks), rows = [head], group = el("div", "bulk-label-list");
  group.setAttribute("role", "menu");
  group.setAttribute("aria-label", "Labels");
  names.forEach(function (n) {
    var have = list.filter(function (t) { return labelsOf(t).indexOf(n) >= 0; }).length;
    var b = item(n, n, have === list.length ? "true" : have ? "mixed" : "false", "menuitemcheckbox");
    b.classList.add("bulk-label");
    b.querySelector(".quick-check").textContent = have && have < list.length ? "–" : "✓";
    group.append(b);
  });
  rows.push(names.length ? group : el("p", "bulk-none", "No labels yet"));
  var form = el("form", "bulk-new");
  var input = el("input");
  input.type = "text";
  input.maxLength = 32;
  input.placeholder = "New label";
  input.setAttribute("aria-label", "New label for " + count(list.length));
  var add = el("button", null, "Add");
  add.type = "submit";
  var err = el("span", "bulk-err"); // also said by the announcer
  form.append(input, add, err);
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var c = cleanLabel(input.value);
    if (c.error) { err.textContent = c.error; announce(c.error); input.focus(); return; }
    closeMenu(true);
    batchEdit(selectedIds(), { labels_add: [c.name] });
  });
  rows.push(form);
  menu.replaceChildren.apply(menu, rows);
}

function place() {
  if (!open) return;
  if (phone()) {
    menu.classList.add("bulk-sheet");
    menu.style.top = menu.style.left = menu.style.bottom = "";
    return;
  }
  menu.classList.remove("bulk-sheet");
  var r = open.button.getBoundingClientRect(), w = menu.offsetWidth, pad = 8;
  menu.style.top = "";
  menu.style.bottom = Math.max(pad, window.innerHeight - r.top + 4) + "px";
  menu.style.left = Math.max(pad, Math.min(r.left, window.innerWidth - w - pad)) + "px";
}

function openMenu(kind, button) {
  if (open) closeMenu(false);
  if (!selectionSize()) return;
  open = { kind: kind, button: button };
  fill(kind);
  open.sig = sigOf(kind);
  menu.hidden = false;
  button.setAttribute("aria-expanded", "true");
  place();
  var list = items(), on = list.filter(function (b) { return b.getAttribute("aria-checked") === "true"; })[0];
  var first = on || list[0] || menu.querySelector("input");
  if (first) focusItem(first);
}

// Focus without scrolling the page, but scroll the menu (it scrolls on
// its own past 420 px: a long Sprint… menu) to show the item.
function focusItem(b) {
  b.focus({ preventScroll: true });
  if (b.scrollIntoView) b.scrollIntoView({ block: "nearest" });
}

function closeMenu(refocus) {
  if (!open) return;
  var b = open.button;
  open = null;
  menu.hidden = true;
  menu.replaceChildren();
  b.setAttribute("aria-expanded", "false");
  if (refocus && !bar.hidden) b.focus({ preventScroll: true });
}

// After a render or a selection change: the same menu with the new values,
// focus kept on the same value.
function refill() {
  if (!open || !selectionSize()) { closeMenu(false); return; }
  var s = sigOf(open.kind);
  if (s === open.sig) { place(); return; }
  var a = document.activeElement, was = menu.contains(a) ? a.dataset.value : undefined;
  if (a && a.tagName === "INPUT" && menu.contains(a)) { open.sig = s; return; } // keep the typed text
  fill(open.kind);
  open.sig = s;
  place();
  if (was !== undefined) {
    var b = items().filter(function (x) { return x.dataset.value === was; })[0];
    if (b) focusItem(b);
  }
}

function choose(b) {
  var kind = open.kind, v = b.dataset.value, ids = selectedIds();
  if (kind === "labels") {
    var all = b.getAttribute("aria-checked") === "true";
    closeMenu(true);
    batchEdit(ids, all ? { labels_remove: [v] } : { labels_add: [v] });
    return;
  }
  closeMenu(true);
  var c = {};
  c[kind] = v;
  batchEdit(ids, c);
}

function onMenuKey(e) {
  var k = e.key, list = items(), i = list.indexOf(document.activeElement), n = list.length;
  var inInput = document.activeElement && document.activeElement.tagName === "INPUT";
  if (k === "Tab") { if (open && open.kind !== "labels") closeMenu(true); return; }
  if (k === "Escape") closeMenu(true);
  else if (inInput || !n) return;
  else if (k === "ArrowDown") list[(i + 1) % n].focus();
  else if (k === "ArrowUp") list[(i - 1 + n) % n].focus();
  else if (k === "Home") list[0].focus();
  else if (k === "End") list[n - 1].focus();
  else if (/^[1-9]$/.test(k) && open.kind !== "labels") { if (list[+k - 1]) choose(list[+k - 1]); }
  else return;
  e.preventDefault();
  e.stopPropagation();
}

// ------------------------------------------------------------ commands

function lanesCommands(n) {
  var who = n + " selected";
  var out = LANES.map(function (l) {
    return { id: "bulk:status:" + l[0], title: "Move " + who + " to " + l[1], group: "Selection",
             keywords: "selection bulk status lane", run: function () { batchEdit(selectedIds(), { status: l[0] }); } };
  });
  PRIORITIES.forEach(function (p) {
    out.push({ id: "bulk:priority:" + p, title: "Set priority of " + who + " to " + p, group: "Selection",
               keywords: "selection bulk", run: function () { batchEdit(selectedIds(), { priority: p }); } });
  });
  OWNERS.forEach(function (o) {
    out.push({ id: "bulk:owner:" + o, title: "Assign " + who + " to " + o, group: "Selection",
               keywords: "selection bulk owner", run: function () { batchEdit(selectedIds(), { owner: o }); } });
  });
  openSprints().forEach(function (s) {
    out.push({ id: "bulk:sprint:" + s.name, title: "Move " + who + " to " + sprintLabel(s.name, true), group: "Selection",
               keywords: "selection bulk", run: function () { batchEdit(selectedIds(), { sprint: s.name }); } });
  });
  out.push({ id: "bulk:labels", title: "Labels of " + who + "…", group: "Selection", keywords: "selection bulk tag",
             run: function () { openMenu("labels", buttons.labels); } });
  out.push({ id: "bulk:clear", title: "Clear selection", group: "Selection", hint: "Esc",
             keywords: "deselect bulk", run: function () { clearSelection(); } });
  return out;
}

registerCommand(function (c) {
  if (state.view !== "board") return [];
  var out = [], card = c && c.task ? boardEl.querySelector('.card[data-id="' + cssEscape(c.task.id) + '"]') : null;
  if (card) {
    out.push({ id: "bulk:lane", title: "Select all in lane", group: "Selection", hint: MAC ? "⌘A" : "Ctrl+A",
               keywords: "selection bulk multi", run: function () { selectLane(card.closest(".lane")); } });
  }
  var n = selectionSize();
  return n ? out.concat(lanesCommands(n)) : out;
});

// ------------------------------------------------------------ wiring

function bindBar() {
  build();
  onSelection(update);
  setConfirm(ask);
  menu.addEventListener("keydown", onMenuKey);
  menu.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[role^=menuitem]") : null;
    if (b && open) choose(b);
  });
  menu.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !menu.contains(to) && to !== open.button) closeMenu(false);
  });
  document.addEventListener("pointerdown", function (e) {
    if (open && !menu.contains(e.target) && !open.button.contains(e.target)) closeMenu(false);
  }, true);
  window.addEventListener("resize", place);
}

function render() {
  if (!bar) return;
  buttons.sprint.hidden = !state.sprints.length;
  if (open) refill();
}

feature({ name: "bulk-bar", order: 362, bind: bindBar, render: render });
