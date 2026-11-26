// PM local board: keeping DOM nodes across renders.
//   - syncChildren() puts a parent's children in a wanted order with few
//     moves, so nodes that stay keep their text selection, hover and focus;
//   - notifyBoard() tells #board's MutationObservers (keys.js, filter.js,
//     phone.js watch its direct children) that the lanes' contents changed,
//     now that board.js keeps the lane nodes instead of replacing them;
//   - tickAgo() moves the "5m ago" labels ([data-ts] elements: cards, the
//     needs-you strip, the Activity feed, the sheet's events) in place, so
//     time passing doesn't re-render anything.
import { ago, boardEl, state } from "/core.js";

// The ago labels' refresh interval; a test page may shorten it.
export var agoTiming = { ms: 60000 };

// Make `want` the children of `parent`, in that order. Returns true when
// anything was inserted, moved or removed.
export function syncChildren(parent, want) {
  var changed = false, keep = new Set(want);
  Array.prototype.slice.call(parent.childNodes).forEach(function (n) {
    if (!keep.has(n)) { parent.removeChild(n); changed = true; }
  });
  for (var i = 0; i < want.length; i++) {
    var cur = parent.childNodes[i] || null;
    if (cur === want[i]) continue;
    changed = true;
    // `cur` moved further down (the next node is the wanted one): take it
    // out, it goes back in at its turn. Otherwise bring the wanted one here.
    if (cur && parent.childNodes[i + 1] === want[i]) parent.removeChild(cur);
    else parent.insertBefore(want[i], cur);
  }
  return changed;
}

// The observers watch #board's childList: one comment in and out again is
// one callback (they read the DOM, not the records).
export function notifyBoard() {
  var m = document.createComment("");
  boardEl.append(m);
  m.remove();
}

export function tickAgo(root) {
  (root || document).querySelectorAll("[data-ts]").forEach(function (n) {
    var s = ago(n.dataset.ts);
    if (n.textContent !== s) n.textContent = s;
  });
}

export function bindAgo() {
  (function again() {
    setTimeout(function () {
      if (!document.hidden && state.ready) tickAgo();
      again();
    }, agoTiming.ms);
  })();
}
