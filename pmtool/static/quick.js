// PM local board: quick edits on a card.
//   - S, P and A on a focused card (or, with a mouse, the card under the
//     pointer) open a small picker for its status, priority or owner; a
//     number key, or the arrows and Enter, picks a value;
//   - right-click on a card, or Shift+F10 / the context-menu key on a
//     focused one, opens the card menu: Open, Change status, Change
//     priority, Change owner, Copy slug. Links, text fields, a text
//     selection in the card and touch (long-press) keep the browser's own
//     menu; on touch the same edits are in the detail sheet and Move menu;
//   - edits go through undo.js's boardEdit() (detail.js's optimistic
//     edit(), then the toast with Undo).
// Like keys.js's Move menu, the popup lives outside the board (polls
// re-render the cards): after each render it follows the task's new card,
// updates the checked value if the task changed, and closes if the card went.
import {
  $, LANES, LANE_LABEL, OWNERS, PRIORITIES, boardEl, cssEscape, el, feature,
  findTask
} from "/core.js";
import { openDetail } from "/detail.js";
import { announce, typing } from "/keys.js";
import { boardEdit, say } from "/undo.js";

var menu = $("quick-menu");
var open = null;     // {id, title, kind, off, at} while the popup is open
var hover = null;    // id of the card under the mouse pointer
var touch = { down: false, t: 0 }; // the last touch or pen press
var mouseAt = 0;     // time of the last right mouse press

var FIELDS = {
  status: { label: "Status", key: "s", values: LANES.map(function (l) { return l[0]; }) },
  priority: { label: "Priority", key: "p", values: PRIORITIES },
  owner: { label: "Owner", key: "a", values: OWNERS }
};
var BY_KEY = { s: "status", p: "priority", a: "owner" };
var ACTIONS = [["open", "Open"], ["status", "Change status"], ["priority", "Change priority"],
               ["owner", "Change owner"], ["copy", "Copy slug"]];

// More card-menu items from other features (favourites.js's star):
// cardAction({ act, label(t), run(id), when?(t) }), listed after Copy slug.
var EXTRA = [];
export function cardAction(spec) { EXTRA.push(spec); }

// Several selected cards (bulk-edit.js): quickGroup({ pick(id), apply(ids,
// kind, value) }). pick(id) is null to edit card `id` alone, else
// {anchor, ids}: S/P/A open the same picker under the anchor's card and
// apply() gets the pick for all of ids.
var GROUP = null;
export function quickGroup(spec) { GROUP = spec; }

function name(t) { return t.title || t.slug || "Untitled task"; }
function value(t, k) { return k === "status" ? t.status || "backlog" : t[k]; }
function text(k, v) { return k === "status" ? LANE_LABEL[v] || v : v; }
function cardEl(id) { return boardEl.querySelector('.card[data-id="' + cssEscape(id) + '"]'); }
function titleEl(id) { return boardEl.querySelector('.card-title[data-id="' + cssEscape(id) + '"]'); }
function items() { return Array.prototype.slice.call(menu.querySelectorAll("[role^=menuitem]")); }

// ------------------------------------------------------------ the popup

function item(role, label, hint) {
  var b = el("button", "move-item quick-item");
  b.type = "button";
  b.tabIndex = -1;
  b.setAttribute("role", role);
  var check = el("span", "quick-check", "✓");
  check.setAttribute("aria-hidden", "true");
  b.append(check, el("span", "quick-label", label));
  if (hint) {
    var h = el("span", "quick-hint", hint);
    h.setAttribute("aria-hidden", "true");
    b.append(h);
    b.setAttribute("aria-keyshortcuts", hint);
  }
  return b;
}

// The popup's content for task `t`; its signature says when a render
// changed what it would show.
function sig(t) { return open.kind + ":" + (FIELDS[open.kind] ? groupValue(t, open.kind) : ""); }

// A picker over several tasks checks a value only when they all have it.
function groupTasks() {
  return (open.ids || []).map(findTask).filter(Boolean);
}
function groupValue(t, k) {
  if (!open.ids) return value(t, k);
  var vs = groupTasks().map(function (x) { return value(x, k); });
  return vs.every(function (v) { return v === vs[0]; }) ? vs[0] : "";
}

function fill(t) {
  var k = open.kind, f = FIELDS[k], list, head = null;
  if (!f) {
    menu.setAttribute("aria-label", "Actions for " + name(t));
    list = ACTIONS.concat(EXTRA.filter(function (x) { return !x.when || x.when(t); }).map(function (x) {
      return [x.act, x.label(t), x.hint];
    })).map(function (a) {
      var b = item("menuitem", a[1], a[2] || (FIELDS[a[0]] ? FIELDS[a[0]].key.toUpperCase() : ""));
      b.dataset.act = a[0];
      return b;
    });
  } else {
    var cur = groupValue(t, k), n = open.ids ? groupTasks().length : 0;
    menu.setAttribute("aria-label", f.label + " of " + name(t));
    head = el("div", "move-head", f.label);
    if (n) { // "Priority of 5 tasks"
      head.textContent = f.label + " of " + n + (n === 1 ? " task" : " tasks");
      menu.setAttribute("aria-label", head.textContent);
    }
    head.setAttribute("aria-hidden", "true");
    list = f.values.map(function (v, i) {
      var b = item("menuitemradio", text(k, v), String(i + 1));
      b.dataset.value = v;
      b.setAttribute("aria-checked", v === cur ? "true" : "false");
      return b;
    });
  }
  menu.dataset.kind = k;
  menu.dataset.sig = sig(t);
  menu.replaceChildren.apply(menu, (head ? [head] : []).concat(list));
}

// Fixed position at the right-click point, or under the card's title (above
// it when there's no room), inside the viewport; kept relative to the card
// so it follows a scroll or a re-render.
function place() {
  if (!open) return;
  var c = cardEl(open.id);
  if (!c) return;
  var r = c.getBoundingClientRect(), o = open.off;
  var x = r.left + o.x, y1 = r.top + o.y1, y2 = r.top + o.y2;
  var w = menu.offsetWidth, h = menu.offsetHeight, gap = 4, pad = 8;
  var top = y2 + gap;
  if (top + h > window.innerHeight - pad && y1 - gap - h >= pad) top = y1 - gap - h;
  menu.style.top = Math.max(pad, Math.min(top, window.innerHeight - h - pad)) + "px";
  menu.style.left = Math.max(pad, Math.min(x, window.innerWidth - w - pad)) + "px";
}

function focusItem(pick) {
  var list = items();
  var b = list.filter(pick || function (x) { return x.getAttribute("aria-checked") === "true"; })[0] || list[0];
  if (b) b.focus({ preventScroll: true });
}

// Open the card menu ("card") or a picker ("status", "priority", "owner")
// for task `id`, at `point` (a right-click) or under the card's title.
export function openQuick(id, kind, point, ids) {
  var t = findTask(id), c = cardEl(id);
  if (!t || !c) return;
  if (!point) c.scrollIntoView({ block: "nearest", inline: "nearest" });
  var r = c.getBoundingClientRect(), off;
  if (point) off = { x: point.x - r.left, y1: point.y - r.top, y2: point.y - r.top };
  else {
    var tr = (titleEl(id) || c).getBoundingClientRect();
    off = { x: tr.left - r.left, y1: tr.top - r.top, y2: tr.bottom - r.top };
  }
  open = { id: id, title: name(t), kind: kind, off: off, at: Date.now(), ids: FIELDS[kind] && ids ? ids : null };
  fill(t);
  menu.hidden = false;
  place();
  focusItem();
}

// From the card menu to a picker, in the same popup.
function switchTo(kind) {
  var t = findTask(open.id);
  if (!t) return close(true);
  open.kind = kind;
  var g = GROUP && GROUP.pick(open.id);
  open.ids = g ? g.ids : null;
  fill(t);
  place();
  focusItem();
}

function close(refocus) {
  if (!open) return;
  var id = open.id;
  open = null;
  var had = menu.contains(document.activeElement);
  menu.hidden = true;
  menu.replaceChildren();
  var n = titleEl(id);
  if (n && (refocus || had)) n.focus({ preventScroll: true });
}

function copySlug(id) {
  var t = findTask(id);
  if (!t) return;
  var s = t.slug;
  function ok() { say("Copied " + s, id); }
  function fallback() {
    var area = el("textarea");
    area.value = s;
    area.setAttribute("readonly", "");
    area.className = "sr-only";
    document.body.append(area);
    area.select();
    var done = false;
    try { done = document.execCommand("copy"); } catch (e) { done = false; }
    area.remove();
    var n = titleEl(id);
    if (n) n.focus({ preventScroll: true });
    if (done) ok(); else say("Couldn't copy the slug: " + s, id);
  }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(s).then(ok, fallback);
  else fallback();
}

function choose(b) {
  var id = open.id, kind = open.kind, act = b.dataset.act, ids = open.ids;
  if (FIELDS[act]) { switchTo(act); return; }
  close(true);
  if (act === "open") openDetail(id);
  else if (act === "copy") copySlug(id);
  else if (EXTRA.some(function (x) { return x.act === act && (x.run(id), true); })) return;
  else if (FIELDS[kind] && ids) GROUP.apply(ids, kind, b.dataset.value);
  else if (FIELDS[kind]) {
    var f = {};
    f[kind] = b.dataset.value;
    boardEdit(id, f);
  }
}

function onMenuKey(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  var list = items(), i = list.indexOf(document.activeElement), k = e.key, n = list.length;
  var field = !e.shiftKey && BY_KEY[k.toLowerCase()];
  if (k === "ArrowDown") list[(i + 1) % n].focus();
  else if (k === "ArrowUp") list[(i - 1 + n) % n].focus();
  else if (k === "Home") list[0].focus();
  else if (k === "End") list[n - 1].focus();
  else if (k === "Enter" || k === " ") { if (i >= 0) choose(list[i]); }
  else if (k === "Escape" || k === "Tab") close(true);
  else if (/^[1-9]$/.test(k) && FIELDS[open.kind]) { if (list[+k - 1]) choose(list[+k - 1]); }
  else if (field) switchTo(field);
  else if (k === "ContextMenu" || (k === "F10" && e.shiftKey)) close(true);
  else return;
  e.preventDefault();
  e.stopPropagation();
}

// ------------------------------------------------------------ opening

// The card with keyboard focus (its title or Move button), else for the
// letter keys the card under the mouse.
function target(orHover) {
  var a = document.activeElement;
  var c = a && a !== document.body && boardEl.contains(a) && a.closest ? a.closest(".card") : null;
  if (c) return c.dataset.id;
  return orHover && hover && cardEl(hover) ? hover : null;
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (typing(e.target) || typing(document.activeElement) || menu.contains(e.target)) return;
  if (document.querySelector("dialog[open]")) return;
  var k = e.key, menuKey = k === "ContextMenu" || (k === "F10" && e.shiftKey);
  var field = !e.shiftKey && !e.repeat && BY_KEY[k.toLowerCase()];
  if (!menuKey && !field) return;
  var id = target(!menuKey);
  if (id && !findTask(id)) id = null;
  var g = field && GROUP ? GROUP.pick(id) : null;
  if (!id && !g) return;
  e.preventDefault();
  openQuick(g ? g.anchor : id, menuKey ? "card" : field, null, g ? g.ids : null);
}

// Right-click on a card. Keyboard-made contextmenu events (Shift+F10, the
// menu key) are handled on keydown; one that still arrives is swallowed.
function onContextMenu(e) {
  var c = e.target.closest ? e.target.closest(".card") : null;
  if (!c || !findTask(c.dataset.id)) return;
  if (e.target.closest("a, input, textarea, select, [contenteditable]")) return;
  if (open && open.id === c.dataset.id && Date.now() - open.at < 600) { e.preventDefault(); return; }
  if (touch.down || Date.now() - touch.t < 1500) return; // a long-press
  var s = window.getSelection ? window.getSelection() : null;
  if (s && !s.isCollapsed && s.toString() && (c.contains(s.anchorNode) || c.contains(s.focusNode))) return;
  e.preventDefault();
  var byMouse = Date.now() - mouseAt < 1500 || e.button === 2;
  openQuick(c.dataset.id, "card", byMouse ? { x: e.clientX, y: e.clientY } : null);
}

// After every board render: follow the task's new card, refresh a picker
// whose value changed, close when the card is gone (and say so).
function afterRender() {
  if (!open) return;
  var t = findTask(open.id);
  if (!t || !cardEl(open.id)) {
    var had = menu.contains(document.activeElement), title = open.title;
    close(false);
    if (had) announce(title + " is no longer on the board");
    return;
  }
  if (menu.dataset.sig !== sig(t)) {
    var a = document.activeElement, inMenu = menu.contains(a);
    var was = inMenu ? (a.dataset.act || a.dataset.value) : null;
    fill(t);
    if (inMenu || a === document.body) {
      focusItem(was ? function (x) { return (x.dataset.act || x.dataset.value) === was; } : null);
    }
  }
  place();
}

export function bindQuick() {
  document.addEventListener("keydown", onKey);
  menu.addEventListener("keydown", onMenuKey);
  menu.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[role^=menuitem]") : null;
    if (b && open) choose(b);
  });
  menu.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !menu.contains(to)) close(false);
  });
  boardEl.addEventListener("contextmenu", onContextMenu);
  // Shift+F10 opened the popup on keydown; its contextmenu lands in it.
  menu.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  boardEl.addEventListener("pointerover", function (e) {
    if (e.pointerType !== "mouse") return;
    var c = e.target.closest ? e.target.closest(".card") : null;
    hover = c ? c.dataset.id : null;
  });
  boardEl.addEventListener("pointerleave", function () { hover = null; });
  document.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "mouse") { if (e.button === 2) mouseAt = Date.now(); }
    else touch = { down: true, t: Date.now() };
    if (open && !menu.contains(e.target)) close(false);
  }, true);
  document.addEventListener("pointerup", function (e) {
    if (e.pointerType !== "mouse") touch = { down: false, t: Date.now() };
  }, true);
  document.addEventListener("pointercancel", function () { touch.down = false; }, true);
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true);
  if (window.MutationObserver) new MutationObserver(afterRender).observe(boardEl, { childList: true });
}

feature({ name: "quick", order: 130, bind: bindQuick });
