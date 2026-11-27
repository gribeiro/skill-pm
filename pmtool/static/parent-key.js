// PM local board: U on a focused card opens the task it is part of (its
// parent). The card's "Part of <parent>" line (relations.js) stays out of
// the Tab order so each card keeps one tab stop; this key and the card
// menu's "Open parent" item are its keyboard way in.
import { boardEl, feature, findTask, state, ui } from "/core.js";
import { announce, typing } from "/keys.js";
import { cardAction } from "/quick.js";

function parentOf(t) {
  if (!t || !t.parent) return null;
  return state.tasks.filter(function (x) { return x.project === t.project && x.slug === t.parent; })[0] || null;
}

function openParent(t, from) {
  var p = parentOf(t);
  if (p && ui.openDetail) ui.openDetail(p.id, from);
  else if (t && t.parent) announce("The parent task “" + t.parent + "” isn't on the board");
  else if (t) announce("“" + (t.title || t.slug) + "” isn't part of another task");
}

cardAction({
  act: "parent", hint: "U",
  label: function (t) { var p = parentOf(t); return "Open parent: " + (p ? p.title || p.slug : t.parent); },
  when: function (t) { return !!t.parent; },
  run: function (id) { openParent(findTask(id), null); }
});

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
  if (e.key !== "u" && e.key !== "U") return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var a = document.activeElement, c = a && boardEl.contains(a) && a.closest ? a.closest(".card") : null;
  if (!c) return;
  e.preventDefault();
  openParent(findTask(c.dataset.id), a);
}

function bindParentKey() { document.addEventListener("keydown", onKey); }

feature({ name: "parent-key", order: 401, bind: bindParentKey });
