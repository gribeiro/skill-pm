// PM local board: a combobox's text stays selected after a reopening click
// (combobox.js). A click on the focused, closed box (after Escape or a
// pick) reopens it with its text selected, so typing replaces it; but when
// the press lands where the last one did (the pointer not moved: a mouse
// at rest, a trackpad tap), Chrome still collapses the selection to a
// caret at the click point, one selectionchange after the click (fixes-s14,
// qa-bug-combobox-reclick-same-point-no-select). holdSelection(input,
// keep) selects the text again on each collapse for half a second, while
// keep() says the box is still open and untyped in.
import { feature } from "/core.js";

var HOLD_MS = 500;

export function holdSelection(input, keep) {
  var until = Date.now() + HOLD_MS;
  function again() {
    if (Date.now() > until || !keep()) document.removeEventListener("selectionchange", again);
    else if (document.activeElement === input && input.selectionStart === input.selectionEnd) input.select();
  }
  document.addEventListener("selectionchange", again);
}

feature({ name: "combo-reselect", order: 770 });
