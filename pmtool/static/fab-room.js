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
import { $, feature } from "/core.js";
import { PHONE_QUERY } from "/phone.js";

var BAND = 48 + 16 + 8;
var queued = false;

function phone() { return !!(window.matchMedia && window.matchMedia(PHONE_QUERY).matches); }

export function placeFab() {
  var fab = $("new-task-fab"), strip = $("needs-strip"), aside = false;
  if (!fab) return;
  if (phone() && strip && strip.getClientRects().length && fab.getClientRects().length) {
    var r = strip.getBoundingClientRect(), h = window.innerHeight;
    // Never while it has focus: a key press must not lose its place.
    aside = r.top < h && r.bottom > h - BAND && document.activeElement !== fab;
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
  // The strip moves without a scroll when the header grows (Filters
  // opened) or the strip itself does (Show all).
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(soon);
    ["needs-strip"].forEach(function (id) { var n = $(id); if (n) ro.observe(n); });
    var head = document.querySelector("header.top");
    if (head) ro.observe(head);
  }
}

feature({ name: "fab-room", order: 263, bind: bind, render: placeFab });
