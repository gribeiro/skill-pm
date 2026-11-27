// PM local board: the pinned peek, for people who can't hold a key down.
// I on a focused card (or a needs-you row) shows the card peek (peek.js)
// and keeps it open without holding anything: the arrow keys move it from
// card to card, each new card is said again, and Esc, I again, a click or
// focus leaving the cards closes it. Mouse users get the same from the card
// menu's "Peek" (right-click or Shift+F10). Neither is offered on touch or
// coarse pointers, nor at phone widths: the sheet is the phone's way.
import { feature, findTask } from "/core.js";
import { typing } from "/keys.js";
import { peekOn, peekPinned, pinPeek, srcOf, unpinPeek } from "/peek.js";
import { cardAction } from "/quick.js";

cardAction({
  act: "peek", hint: "I",
  label: function () { return "Peek"; },
  when: function () { return peekOn(); },
  run: function (id) { if (findTask(id)) pinPeek(id, "card"); }
});

// After the board's own keys (go-keys.js takes G then I first, and
// prevents its default), before the plugins' (window, bubble).
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
  if (e.key !== "i" && e.key !== "I") return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  if (peekPinned()) { e.preventDefault(); unpinPeek(true); return; }
  var a = document.activeElement, src = srcOf(a);
  if (!src || !peekOn()) return;
  e.preventDefault();
  pinPeek(a.dataset.id, src);
}

function bindPeekPin() { document.addEventListener("keydown", onKey); }

feature({ name: "peek-pin", order: 521, bind: bindPeekPin });
