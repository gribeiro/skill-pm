// PM local board: on a phone the floating Ask the PM button gives way to
// the Needs you strip (board-nits-from-demo-shots). The button rests over
// the bottom right of the screen; with the strip there (the page scrolled
// so, or pushed down by an open Filters) it covered the rows' titles and
// answer buttons. While the strip reaches into the button's band (its
// 48 px, its 16 px inset and a gap) the button steps aside (hidden, out of
// the tab order), as it does for the selection bar, and comes back once
// the strip has scrolled past; a folded 48 px circle still hid a title's
// end. The rows carry their own answers; C and the command menu ask. Cards
// in the lanes keep the lanes' pattern (room after the last one, main
// .wrap's bottom padding). css/895-board-nits.css hides it.
// The same holds for every banner between the lane tabs and the lanes, not
// only the strip (phone-ask-button-covers-advice-card): the sprint strip,
// the PM's advice card ("2 of 3 worker slots free..."), a squad's goal, or
// any row a feature puts there. banners() is main .wrap's visible children
// before the lanes, so a new one is covered without a change here.
// On pages without lanes, give text and controls in the button's footprint
// the same priority. The shared bottom padding alone only helps once the
// user has scrolled far enough.
import { $, feature } from "/core.js";
import { PHONE_QUERY } from "/phone.js";

var BAND = 48 + 16 + 8;
var queued = false;

function phone() { return !!(window.matchMedia && window.matchMedia(PHONE_QUERY).matches); }

export function banners() {
  var out = [], n = document.querySelector("main > .wrap > .board-layout");
  while (n && (n = n.previousElementSibling)) if (n.getClientRects().length) out.push(n);
  return out;
}

function pageContentInWay(fab) {
  var layout = document.querySelector("main > .wrap > .board-layout");
  if (!layout || layout.getClientRects().length) return false;
  // Offsets give the fixed button's resting position even while translated
  // aside. Testing its animated rect would make it flicker.
  var left = fab.offsetLeft, top = fab.offsetTop;
  var right = left + fab.offsetWidth, bottom = top + fab.offsetHeight;
  var range = document.createRange();
  function overlaps(r) {
    return r.width > 0 && r.height > 0 && r.left < right && r.right > left && r.top < bottom && r.bottom > top;
  }
  function blocks(n) {
    if (n.nodeType === Node.TEXT_NODE && n.data.trim()) {
      range.selectNodeContents(n);
      return Array.prototype.some.call(range.getClientRects(), overlaps);
    }
    if (n.nodeType !== Node.ELEMENT_NODE || !overlaps(n.getBoundingClientRect()) ||
        n.matches(".sr-only") || getComputedStyle(n).visibility !== "visible") return false;
    if (n.matches("button, a[href], input, select, textarea, summary, [role=button]")) return true;
    return Array.prototype.some.call(n.childNodes, blocks);
  }
  return Array.prototype.some.call(layout.parentElement.children, blocks);
}

function keyFocus(n) {
  try { return n.matches(":focus-visible"); } catch (e) { return true; }
}

export function placeFab() {
  var fab = $("new-task-fab"), aside = false, h = window.innerHeight;
  if (!fab) return;
  // Never while it has keyboard focus: a key press must not lose its place.
  // Focus a tap left on it doesn't count (phone-fab-covers-needs-form):
  // closing the Ask the PM box hands focus back to the button, and it then
  // stayed over the Needs you strip, an open answer form's Send and image
  // tiles included, at every scroll position until focus moved on.
  if (phone() && fab.getClientRects().length && (document.activeElement !== fab || !keyFocus(fab))) {
    aside = banners().some(function (n) { var r = n.getBoundingClientRect(); return r.top < h && r.bottom > h - BAND; }) ||
      pageContentInWay(fab);
  }
  if (fab.classList.contains("is-aside") !== aside) fab.classList.toggle("is-aside", aside);
}

function soon() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(function () { queued = false; placeFab(); });
}

function bind() {
  window.addEventListener("scroll", soon, { passive: true });
  window.addEventListener("resize", soon);
  // Focus leaving the button (Tab on, a tap elsewhere) or reaching it.
  document.addEventListener("focusin", soon);
  document.addEventListener("focusout", soon);
  // The banners move without a scroll when the header grows (Filters
  // opened) or one of them does (Show all, the advice card coming).
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(soon);
    ["main > .wrap", "header.top", "#new-task-fab"].forEach(function (q) { var n = document.querySelector(q); if (n) ro.observe(n); });
  }
}

feature({ name: "fab-room", order: 263, bind: bind, render: soon });
