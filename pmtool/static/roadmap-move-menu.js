// PM local board: a Roadmap goal's Move menu and its phone buttons
// (roadmap-list.js puts them on every goal that has not started).
//   - Move (quiet, aria-haspopup="menu"): Move to top, Move up, Move down,
//     Move to position…; an item that would change nothing is
//     aria-disabled. Arrows, Home and End move in the menu, Esc closes it
//     and focus goes back to Move; Tab or a click outside closes it.
//   - Move to position… opens a small form in place under the card: the
//     goal's place in the page's own numbering (the numbers on the line),
//     clamped to where it can go; Enter or Move applies, Esc or Cancel
//     closes it.
//   - On a phone (css/805-roadmap-move.css) the grip gives way to Move up
//     and Move down buttons beside the title: dragging is off there, so a
//     finger on the list always scrolls.
// spec() is asked when the menu opens, so it reads the latest order:
// {top, up, down: a move's body or null; lo, hi, here: numbers; at(n): a
// body or null}. run(body, sel) moves (roadmap-move.js).
import { el, feature } from "/core.js";
import { announce } from "/keys.js";

var menu = null, open = null;

function q(t) { return "“" + t + "”"; }

function ensure() {
  if (menu) return menu;
  menu = el("div", "move-menu rm-move-menu");
  menu.id = "rm-move-menu";
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  menu.addEventListener("keydown", onMenuKey);
  menu.addEventListener("click", function (e) {
    var b = e.target.closest('[role="menuitem"]');
    if (b) choose(b);
  });
  document.body.append(menu);
  document.addEventListener("pointerdown", function (e) {
    if (open && !menu.contains(e.target) && e.target !== open.button && !open.button.contains(e.target)) closeMenu(false);
  }, true);
  window.addEventListener("resize", function () { if (open) closeMenu(false); });
  return menu;
}

function rows() { return Array.prototype.slice.call(menu.querySelectorAll('[role="menuitem"]')); }

function item(label, act, off) {
  var b = el("button", "move-item", label);
  b.type = "button";
  b.tabIndex = -1;
  b.dataset.act = act;
  b.setAttribute("role", "menuitem");
  if (off) b.setAttribute("aria-disabled", "true");
  return b;
}

function place(button) {
  var r = button.getBoundingClientRect(), w = menu.offsetWidth, h = menu.offsetHeight, pad = 8;
  var top = r.bottom + 4;
  if (top + h > window.innerHeight - pad && r.top - 4 - h >= pad) top = r.top - 4 - h;
  menu.style.top = Math.max(pad, top) + "px";
  menu.style.left = Math.max(pad, Math.min(r.right - w, window.innerWidth - w - pad)) + "px";
}

function openMenu(it, button, opts, last) {
  ensure();
  if (open) closeMenu(false);
  var s = opts.spec();
  open = { it: it, button: button, opts: opts, spec: s };
  menu.setAttribute("aria-label", "Move " + q(it.title));
  var head = el("div", "move-head", "Move");
  head.setAttribute("aria-hidden", "true");
  menu.replaceChildren(head, item("Move to top", "top", !s.top), item("Move up", "up", !s.up),
                       item("Move down", "down", !s.down), item("Move to position…", "at", s.lo >= s.hi));
  menu.hidden = false;
  button.setAttribute("aria-expanded", "true");
  place(button);
  var list = rows();
  list[last ? list.length - 1 : 0].focus({ preventScroll: true });
}

function closeMenu(refocus) {
  if (!open) return;
  var b = open.button;
  open = null;
  menu.hidden = true;
  menu.replaceChildren();
  b.setAttribute("aria-expanded", "false");
  if (refocus && b.isConnected) b.focus({ preventScroll: true });
}

function choose(b) {
  if (!open) return;
  var o = open, act = b.dataset.act;
  if (b.getAttribute("aria-disabled") === "true") {
    announce(act === "at" ? "There is nowhere else for " + q(o.it.title) + " to go" : q(o.it.title) + " is already there");
    return;
  }
  closeMenu(true);
  if (act === "at") { o.opts.askPosition(o.spec); return; }
  o.opts.run(o.spec[act], ".rm-move");
}

function onMenuKey(e) {
  var list = rows(), i = list.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    list[(i + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length].focus();
  } else if (e.key === "Home" || e.key === "End") {
    e.preventDefault();
    list[e.key === "Home" ? 0 : list.length - 1].focus();
  } else if (e.key === "Escape") {
    e.preventDefault();
    e.stopPropagation();
    closeMenu(true);
  } else if (e.key === "Tab") closeMenu(false);
  e.stopPropagation(); // the list's Alt+arrows are not for the menu
}

// The Move button. opts: {spec(), run(body, sel), askPosition(spec)}.
export function moveButton(it, opts) {
  var b = el("button", "quiet rm-move", "Move");
  b.type = "button";
  b.setAttribute("aria-label", "Move " + q(it.title));
  b.setAttribute("aria-haspopup", "menu");
  b.setAttribute("aria-controls", "rm-move-menu");
  b.setAttribute("aria-expanded", "false");
  b.addEventListener("click", function () {
    if (open && open.button === b) closeMenu(true); else openMenu(it, b, opts, false);
  });
  b.addEventListener("keydown", function (e) {
    if ((e.key !== "ArrowDown" && e.key !== "ArrowUp") || e.altKey) return;
    e.preventDefault();
    e.stopPropagation();
    openMenu(it, b, opts, e.key === "ArrowUp");
  });
  return b;
}

// The phone's Move up and Move down (hidden from 641 px: the grip and Alt+arrows
// do it there).
export function stepButtons(it, opts) {
  var box = el("span", "rm-steps");
  [["up", "↑", "Move " + q(it.title) + " up"], ["down", "↓", "Move " + q(it.title) + " down"]].forEach(function (d) {
    var b = el("button", "quiet rm-step rm-step-" + d[0], d[1]);
    b.type = "button";
    b.setAttribute("aria-label", d[2]);
    b.addEventListener("click", function () {
      var s = opts.spec();
      if (!s[d[0]]) { announce(q(it.title) + " is already " + (d[0] === "up" ? "at the top" : "at the bottom")); return; }
      opts.run(s[d[0]], ".rm-step-" + d[0]);
    });
    box.append(b);
  });
  return box;
}

// Move to position…, in place under the card. Resolves nothing: the form
// calls run() and closes.
export function positionForm(li, it, spec, opts) {
  var old = li.querySelector(":scope > .rm-move-at");
  if (old) old.remove();
  var f = el("form", "rm-move-at"), id = "rm-move-at-" + it.id;
  var field = el("div", "field"), lab = el("label", null, "Move " + q(it.title) + " to position");
  lab.htmlFor = id;
  var input = el("input");
  input.type = "number";
  input.id = id;
  input.min = String(spec.lo);
  input.max = String(spec.hi);
  input.value = String(spec.here);
  input.inputMode = "numeric";
  var hint = el("p", "muted small rm-move-at-hint", "From " + spec.lo + " to " + spec.hi + " (now " + spec.here + ")");
  hint.id = id + "-hint";
  input.setAttribute("aria-describedby", hint.id);
  field.append(lab, input, hint);
  var acts = el("div", "rm-move-acts"), cancel = el("button", null, "Cancel"), go = el("button", "primary", "Move");
  cancel.type = "button";
  go.type = "submit";
  acts.append(cancel, go);
  f.append(field, acts);
  function close(back) {
    f.remove();
    li.classList.remove("rm-hold");
    if (back) opts.back();
  }
  cancel.addEventListener("click", function () { close(true); });
  f.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    e.preventDefault();
    e.stopPropagation();
    close(true);
  });
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var n = Math.round(Number(input.value));
    if (!isFinite(n) || input.value === "") { input.setAttribute("aria-invalid", "true"); input.focus(); return; }
    n = Math.max(spec.lo, Math.min(spec.hi, n));
    close(false);
    opts.run(n === spec.here ? null : spec.at(n), ".rm-move");
  });
  li.classList.add("rm-hold");
  li.append(f);
  input.focus();
  input.select();
  return f;
}

export function menuOpen() { return !!open; }

feature({ name: "roadmap-move-menu", order: 804 });
