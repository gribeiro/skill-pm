// PM local board: the Activity rail's room beside a short board. From 1280 px
// the rail sits next to the lanes (css/100-feed.css) and no longer sets the
// height of their row, so a board that fits the window doesn't scroll down
// past its lanes to show the rest of the rail. It may still grow to the
// window's bottom edge (less main's bottom padding): --rail-room on
// .board-layout is that space, measured from the row's top in the document,
// so filling it never makes the page scroll.
import { feature } from "/core.js";

var layout = null, last = "";

function measure() {
  if (!layout || !layout.isConnected) return;
  var top = layout.getBoundingClientRect().top + window.scrollY;
  var pad = parseFloat(getComputedStyle(layout.parentElement).paddingBottom) || 0;
  var room = Math.max(0, Math.floor(document.documentElement.clientHeight - top - pad)) + "px";
  if (room === last) return;
  last = room;
  layout.style.setProperty("--rail-room", room);
}

var frame = 0;
function later() {
  if (frame) return;
  frame = requestAnimationFrame(function () { frame = 0; measure(); });
}

function bindRailRoom() {
  layout = document.querySelector("main .board-layout");
  if (!layout) return;
  measure();
  window.addEventListener("resize", measure);
  if (!window.ResizeObserver) return;
  // What sits above the row (sprint strip, needs-you, a notice) changes its
  // top; the row's own height changing is harmless (same top, same room).
  // Measured in the next frame, not in the callback: a new --rail-room
  // resizes the rail and so the observed .wrap, and doing that inside the
  // callback logged "ResizeObserver loop completed with undelivered
  // notifications" (resizeobserver-loop-warning).
  var ro = new ResizeObserver(later);
  ro.observe(layout.parentElement);
  for (var el = layout.previousElementSibling; el; el = el.previousElementSibling) ro.observe(el);
  var head = document.querySelector("header.top");
  if (head) ro.observe(head);
}

feature({ name: "rail-room", order: 372, bind: bindRailRoom, render: measure });
