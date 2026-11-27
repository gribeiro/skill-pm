// PM local board: scrolling in a combobox's list (combobox.js). The list
// is its popover (overflow-y: auto, max-height 320 px), so it scrolls on
// its own: a scroll inside it (the wheel, a touch drag, a highlight
// scrolled into view) isn't a move of the page and must not re-place the
// list (placing it measures with no max-height, which resets the scroll
// to the top: qa-bug-sprint-picker-list-wont-scroll). The keys move the
// highlight and the list follows it; a group's first row brings its
// heading into view too when the highlight moves up.
import { feature } from "/core.js";

// Home and End: the first or last enabled row; Page Up / Page Down: 8
// rows (about one list's height), clamped (combobox.js moveActive()).
export var PAGE_KEYS = { Home: "first", End: "last", PageUp: -8, PageDown: 8 };

// True for a scroll event of the list itself (or anything in it).
export function ownScroll(e, pop) {
  return !!(e && e.type === "scroll" && e.target && e.target.nodeType === 1 && pop.contains(e.target));
}

// The highlighted row into view; for a group's first row, its heading
// as well (the row stays in view: heading and row fit in the list).
export function scrollToRow(row) {
  if (!row || !row.scrollIntoView) return;
  row.scrollIntoView({ block: "nearest" });
  var head = row.previousElementSibling;
  if (head && head.classList.contains("combo-head")) head.scrollIntoView({ block: "nearest" });
}

feature({ name: "combo-scroll", order: 640 });
