// PM local board: resizing the Roadmap's dialogue with the product owner
// (roadmap.js builds the page's .rm-layout, roadmap-dialogue.js its aside).
// From 1024 px, where the goals and the dialogue sit side by side, a divider
// in the gap between them (role separator, vertical) changes the dialogue's
// width:
//   - drag it with a mouse, pen or finger (pointer events with capture; Esc
//     or a pointer cancel puts the width back); a double-click resets it;
//   - keys on it: Left widens the dialogue and Right narrows it (the divider
//     moves the way the arrow points), 16 px a step, 64 px with Shift; Home
//     or Enter resets it, End makes it as wide as allowed.
// The width is never under MIN, nor so wide that the goals get under
// GOALS_MIN; the clamp is CSS (css/808-roadmap-resize.css: clamp() over
// --rm-dlg-w), so a saved width the window can't hold shows clamped and
// comes back when the window is wide enough again. The chosen width is kept
// in this browser (localStorage, prefs.js readLocal/writeLocal) and set on
// the root before the page is first drawn, so it never jumps. Below 1024 px
// the divider is not shown and nothing is stored.
// The divider is built once and lives in .rm-layout (absolutely placed, so
// the grid keeps its two columns): polls and repaints don't touch it.
import { el, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { readLocal, writeLocal } from "/prefs.js";

export var KEY = "pm-roadmap-dialogue-width";
export var DEFAULT = 400, MIN = 320, GOALS_MIN = 480, STEP = 16, BIG = 64;
var SIDE = "(min-width: 1024px)", DRAG_PX = 3;
var root = document.documentElement, side = window.matchMedia(SIDE);
var layout = null, bar = null, observed = null, drag = null, frame = 0, down = new Set();

// A saved width, or null: whole pixels in a sane range only.
export function saved() {
  var v = readLocal(KEY);
  return typeof v === "number" && isFinite(v) && v >= MIN && v <= 20000 ? Math.round(v) : null;
}

// Show `w` (or the default when null); only the root's custom property.
function apply(w) {
  if (w === null) root.style.removeProperty("--rm-dlg-w");
  else root.style.setProperty("--rm-dlg-w", w + "px");
}
apply(saved());   // before bind: the page is drawn with it from the start

function gap() { return parseFloat(getComputedStyle(layout).columnGap) || 0; }
export function limits() {
  var room = layout ? layout.clientWidth - gap() - GOALS_MIN : MIN;
  return { min: MIN, max: Math.max(MIN, Math.floor(room)) };
}
function clamp(w) { var l = limits(); return Math.min(l.max, Math.max(l.min, Math.round(w))); }
function wanted() { var s = saved(); return s === null ? DEFAULT : s; }
export function shown() { return clamp(drag && drag.now !== null ? drag.now : wanted()); }
function active() { return !!(layout && bar && side.matches && !layout.hidden && bar.offsetParent); }

// The separator's values, and the line's height (the dialogue's).
function sync() {
  frame = 0;
  if (!bar) return;
  var l = limits(), now = active() ? shown() : clamp(wanted());
  setAttr("aria-valuemin", String(l.min));
  setAttr("aria-valuemax", String(l.max));
  setAttr("aria-valuenow", String(now));
  setAttr("aria-valuetext", "Dialogue " + now + " pixels wide");
  var panel = document.getElementById("rm-dialogue");
  if (panel && observed !== panel && window.ResizeObserver) { ro.observe(panel); observed = panel; }
  var h = panel ? Math.round(panel.getBoundingClientRect().height) + "px" : "";
  if (bar.style.getPropertyValue("--rm-line-h") !== h) bar.style.setProperty("--rm-line-h", h);
}
function setAttr(k, v) { if (bar.getAttribute(k) !== v) bar.setAttribute(k, v); }
function later() { if (!frame) frame = requestAnimationFrame(sync); }
var ro = window.ResizeObserver ? new ResizeObserver(later) : null;

// Keep `w` (clamped to what the window holds now) and show it.
function keep(w) {
  var v = clamp(w);
  writeLocal(KEY, v);
  apply(v);
  sync();
  return v;
}
export function reset() {
  writeLocal(KEY, null);
  apply(null);
  sync();
  announce("Dialogue back to its default width");
}

// ------------------------------------------------------------ pointer

function onDown(e) {
  if (!e.isPrimary || e.button !== 0 || drag || !active()) return;
  // Another pointer is already down (a finger dragging a goal's grip):
  // only one drag at a time.
  if ([...down].some(function (id) { return id !== e.pointerId; })) return;
  e.preventDefault();   // no text selection, no compatibility mousedown
  bar.focus({ preventScroll: true });
  try { bar.setPointerCapture(e.pointerId); } catch (err) { /* already gone */ }
  drag = { id: e.pointerId, x0: e.clientX, w0: shown(), was: saved(), now: null };
  root.classList.add("rm-resizing");
}
function onMove(e) {
  if (!drag || e.pointerId !== drag.id) return;
  var dx = e.clientX - drag.x0;
  if (drag.now === null && Math.abs(dx) < DRAG_PX) return;
  e.preventDefault();
  drag.now = clamp(drag.w0 - dx);   // the dialogue is on the right: left widens it
  apply(drag.now);
  sync();
}
function finish(commit) {
  if (!drag) return;
  var d = drag;
  drag = null;
  root.classList.remove("rm-resizing");
  try { if (bar.hasPointerCapture(d.id)) bar.releasePointerCapture(d.id); } catch (err) { /* gone */ }
  if (commit && d.now !== null) keep(d.now);
  else { apply(d.was); sync(); }
}
function onUp(e) { if (drag && e.pointerId === drag.id) finish(true); }
function onCancel(e) { if (drag && e.pointerId === drag.id) finish(false); }

// Every pointer that is down, so a second one starts neither drag; while
// the divider is dragged, another pointer's press goes nowhere.
window.addEventListener("pointerdown", function (e) {
  down.add(e.pointerId);
  if (drag && e.pointerId !== drag.id) { e.preventDefault(); e.stopPropagation(); }
}, true);
["pointerup", "pointercancel"].forEach(function (t) {
  window.addEventListener(t, function (e) { down.delete(e.pointerId); }, true);
});
window.addEventListener("keydown", function (e) {
  if (drag && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); }
}, true);

// ------------------------------------------------------------ keys

function onKey(e) {
  if (e.altKey || e.ctrlKey || e.metaKey || drag) return;
  var k = e.key, step = e.shiftKey ? BIG : STEP;
  if (k === "ArrowLeft") keep(shown() + step);
  else if (k === "ArrowRight") keep(shown() - step);
  else if (k === "End") keep(limits().max);
  else if (k === "Home" || k === "Enter") reset();
  else return;
  e.preventDefault();
  e.stopPropagation();
}

// ------------------------------------------------------------ mount

function mount() {
  if (bar) return;
  layout = document.querySelector("#roadmap-view .rm-layout");
  if (!layout) return;
  bar = el("div", "rm-resize");
  bar.id = "rm-resize";
  bar.tabIndex = 0;
  bar.setAttribute("role", "separator");
  bar.setAttribute("aria-orientation", "vertical");
  bar.setAttribute("aria-label", "Resize the dialogue");
  bar.setAttribute("aria-controls", "rm-dialogue");
  bar.setAttribute("aria-keyshortcuts", "ArrowLeft ArrowRight Shift+ArrowLeft Shift+ArrowRight Home End Enter");
  bar.title = "Drag to resize the dialogue. Double-click for the default width.";
  var line = el("span", "rm-resize-line");
  line.setAttribute("aria-hidden", "true");
  bar.append(line);
  bar.addEventListener("pointerdown", onDown);
  bar.addEventListener("pointermove", onMove);
  bar.addEventListener("pointerup", onUp);
  bar.addEventListener("pointercancel", onCancel);
  bar.addEventListener("lostpointercapture", onCancel);
  bar.addEventListener("dblclick", function (e) { e.preventDefault(); reset(); });
  bar.addEventListener("keydown", onKey);
  layout.append(bar);
  if (ro) ro.observe(layout);
  // Narrower than side by side mid-drag: the drag ends, nothing is kept.
  side.addEventListener("change", function () { if (!side.matches) finish(false); later(); });
  window.addEventListener("storage", function (e) { if (e.key === KEY && !drag) { apply(saved()); later(); } });
  sync();
}

function render() {
  mount();
  if (bar && state.view === "roadmap") later();
}

feature({ name: "roadmap-resize", order: 808, bind: mount, render: render });
