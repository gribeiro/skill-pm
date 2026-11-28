// PM local board: the selection bar's Model… and Size… menus (model routing,
// docs/routing.md). bulk-bar.js is full, so this module adds two buttons to
// its actions (before Clear) and owns their menu, built as the bar's own
// menus are: a menu above its button (a bottom sheet on a phone), headed
// "Model of 3 tasks"; one item per choice, checked when every selected task
// has it; arrows, Home/End, 1-9, Esc and Tab as in the bar. Model…: "Use the
// rules" (the task's own model cleared) and each model that is on; it hides
// while no model is on. Size…: Not set, S, M, L. A pick goes to every
// selected task through bulk-write.js (one undoable batch).
import { $, el, feature, findTask } from "/core.js";
import { count } from "/bulk-model.js";
import { batchEdit } from "/bulk-write.js";
import { onSelection, selectedIds, selectionSize } from "/bulk-edit.js";
import { enabledModels, loadModels } from "/settings-models.js";

var PHONE = "(max-width: 640px)";
var KINDS = [["model", "Model…", "Model"], ["size", "Size…", "Size"]];
var SIZES = [["", "Not set"], ["S", "S (small)"], ["M", "M (medium)"], ["L", "L (large)"]];
var menu, buttons = {};
var open = null; // {kind, button, sig} while a menu is open

function tasks() { return selectedIds().map(findTask).filter(Boolean); }
function phone() { return !!window.matchMedia && window.matchMedia(PHONE).matches; }

// [[value, label]]: "" routes by the rules (model) or clears the size.
export function choices(kind, models) {
  if (kind === "size") return SIZES.slice();
  return [["", "Use the rules"]].concat(models.map(function (m) { return [m.name, m.name]; }));
}

// The value every selected task has, or null when they differ.
export function commonValue(kind, list) {
  var vs = list.map(function (t) { return t[kind] || ""; });
  return vs.length && vs.every(function (v) { return v === vs[0]; }) ? vs[0] : null;
}

// ------------------------------------------------------------ the buttons

function build() {
  var actions = document.querySelector("#bulk-bar .bulk-actions");
  if (!actions) return false;
  var clear = actions.querySelector(".bulk-clear");
  KINDS.forEach(function (k) {
    var b = el("button", "bulk-act", k[1]);
    b.type = "button";
    b.dataset.kind = k[0];
    b.setAttribute("aria-haspopup", "menu");
    b.setAttribute("aria-expanded", "false");
    b.setAttribute("aria-controls", "bulk-route-menu");
    b.addEventListener("click", function () {
      if (open && open.kind === k[0]) closeMenu(true); else openMenu(k[0], b);
    });
    buttons[k[0]] = b;
    actions.insertBefore(b, clear);
  });
  menu = el("div", "move-menu bulk-menu bulk-route-menu");
  menu.id = "bulk-route-menu";
  menu.hidden = true;
  menu.setAttribute("role", "menu");
  document.body.append(menu);
  return true;
}

function showButtons() {
  var none = !enabledModels().length;
  if (buttons.model.hidden !== none) buttons.model.hidden = none;
  if (none && open && open.kind === "model") closeMenu(false);
}

// ------------------------------------------------------------ the menu

function items() { return Array.prototype.slice.call(menu.querySelectorAll("[role=menuitemradio]")); }

function sigOf(kind) {
  var list = tasks();
  return kind + "|" + list.length + "|" + String(commonValue(kind, list)) + JSON.stringify(choices(kind, enabledModels()));
}

function item(label, value, checked) {
  var b = el("button", "move-item quick-item");
  b.type = "button";
  b.tabIndex = -1;
  b.setAttribute("role", "menuitemradio");
  b.setAttribute("aria-checked", checked ? "true" : "false");
  var c = el("span", "quick-check", "✓");
  c.setAttribute("aria-hidden", "true");
  b.append(c, el("span", "quick-label", label));
  b.dataset.value = value;
  return b;
}

function fill(kind) {
  var list = tasks(), of = KINDS.filter(function (k) { return k[0] === kind; })[0][2] + " of " + count(list.length);
  var head = el("div", "move-head", of);
  head.setAttribute("aria-hidden", "true");
  menu.dataset.kind = kind;
  menu.setAttribute("aria-label", of);
  var cur = commonValue(kind, list);
  menu.replaceChildren.apply(menu, [head].concat(choices(kind, enabledModels()).map(function (v) {
    return item(v[1], v[0], v[0] === cur);
  })));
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

function focusItem(b) {
  b.focus({ preventScroll: true });
  if (b.scrollIntoView) b.scrollIntoView({ block: "nearest" });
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
  if (on || list[0]) focusItem(on || list[0]);
}

function closeMenu(refocus) {
  if (!open) return;
  var b = open.button;
  open = null;
  menu.hidden = true;
  menu.replaceChildren();
  b.setAttribute("aria-expanded", "false");
  var bar = $("bulk-bar");
  if (refocus && bar && !bar.hidden) b.focus({ preventScroll: true });
}

// After a render, a poll or a selection change: the same menu with the new
// values, focus kept on the same value.
function refill() {
  if (!open) return;
  if (!selectionSize()) { closeMenu(false); return; }
  var s = sigOf(open.kind);
  if (s === open.sig) { place(); return; }
  var a = document.activeElement, was = menu.contains(a) ? a.dataset.value : undefined;
  fill(open.kind);
  open.sig = s;
  place();
  if (was !== undefined) {
    var b = items().filter(function (x) { return x.dataset.value === was; })[0];
    if (b) focusItem(b);
  }
}

function choose(b) {
  var kind = open.kind, c = {};
  c[kind] = b.dataset.value;
  var ids = selectedIds();
  closeMenu(true);
  batchEdit(ids, c);
}

function onKey(e) {
  var k = e.key, list = items(), i = list.indexOf(document.activeElement), n = list.length;
  if (k === "Tab") { closeMenu(true); return; }
  if (k === "Escape") closeMenu(true);
  else if (!n) return;
  else if (k === "ArrowDown") list[(i + 1) % n].focus();
  else if (k === "ArrowUp") list[(i - 1 + n) % n].focus();
  else if (k === "Home") list[0].focus();
  else if (k === "End") list[n - 1].focus();
  else if (/^[1-9]$/.test(k)) { if (list[+k - 1]) choose(list[+k - 1]); }
  else return;
  e.preventDefault();
  e.stopPropagation();
}

// ------------------------------------------------------------ wiring

function bind() {
  if (!build()) return;
  showButtons();
  loadModels().then(showButtons, function () {});
  onSelection(function (n) { if (!n) closeMenu(false); else refill(); });
  menu.addEventListener("keydown", onKey);
  menu.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[role=menuitemradio]") : null;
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
  if (!menu) return;
  showButtons();
  refill();
}

// Settings > Models changed a model: the Model… list follows.
function onEvents(events) {
  if (!menu || !events.some(function (e) { return /^model_/.test(e.kind); })) return;
  loadModels(true).then(render, function () {});
}

feature({ name: "bulk-route-menu", order: 790, bind: bind, render: render, onEvents: onEvents });
