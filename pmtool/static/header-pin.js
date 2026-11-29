// PM local board: the sticky header keeps to its share of the screen
// (qa-bug-phone-filters-taller-than-screen; docs/design/direction.md,
// Header, "The header sticks while it fits").
// header.top sticks to the top of the window (010-header.css). On a phone
// the open Filters disclosure holds the page links, the plugins' pages,
// the pickers, Show closed, the mode switch and the search row: it made
// the stuck header taller than the screen, and the board under it, and the
// disclosure's own last rows, could not be reached. One rule, not a
// breakpoint per state: the header sticks only while it is at most SHARE
// of the visible screen (the visual viewport, which the on-screen keyboard
// shortens). Taller (Filters open on a phone, a landscape phone, the
// keyboard up) it gets .is-unpinned and scrolls with the page like any
// other block (css/850-header-pin.css), so all of it and the board under
// it are reached by scrolling; closed again, it sticks again. It is
// measured whenever the header, the window or the visual viewport changes
// size, so it holds for whatever a feature adds to the header.
// Escape closes an open Filters disclosure (when focus is in the header or
// on nothing, and nothing else used the key) and puts focus on its button,
// whose aria-expanded says it is collapsed.
import { $, feature } from "/core.js";

export var SHARE = 0.4;

var head = null;

function visibleHeight() {
  var vv = window.visualViewport, h = window.innerHeight;
  return vv ? Math.min(h, vv.height) : h;
}

// The header's height is the same pinned or not, so this never flips back
// and forth on its own.
export function check() {
  if (!head) return;
  var r = head.getBoundingClientRect();
  var off = r.height > SHARE * visibleHeight();
  if (off === head.classList.contains("is-unpinned")) return;
  head.classList.toggle("is-unpinned", off);
  if (!off) return;
  // It was stuck at the top of a scrolled page: keep it where it was drawn
  // (so opening Filters there shows the disclosure, not the page's middle).
  var moved = head.getBoundingClientRect().top - r.top;
  if (Math.abs(moved) > 1) window.scrollBy(0, moved);
}

function onKey(e) {
  if (e.key !== "Escape" || e.defaultPrevented || e.isComposing) return;
  var toggle = $("filters-toggle");
  if (!toggle || toggle.hidden || toggle.getAttribute("aria-expanded") !== "true") return;
  if (document.querySelector("dialog[open]")) return;
  var t = e.target;
  if (t !== document.body && t !== document.documentElement && !(t.closest && t.closest("header.top"))) return;
  if (t.closest && t.closest('[role="menu"], [role="listbox"], [popover], .combo-pop')) return;
  e.preventDefault();
  toggle.click(); // phone.js: the class and aria-expanded
  toggle.focus();
}

function bind() {
  head = document.querySelector("header.top");
  if (!head) return;
  if (window.ResizeObserver) new ResizeObserver(check).observe(head);
  window.addEventListener("resize", check);
  if (window.visualViewport) window.visualViewport.addEventListener("resize", check);
  document.addEventListener("keydown", onKey);
  check();
}

feature({ name: "header-pin", order: 850, bind: bind });
