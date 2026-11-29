// PM local board: text that ends at a word. A CSS ellipsis (text-overflow
// or line-clamp) cuts wherever the box ends, often between two letters of
// a word ("Board poli…"); the design pass's rule is no ellipsis that cuts
// a word (docs/design/pass-2.md). fitWords() keeps the most whole words
// that fit, then "…", in a box whose CSS ellipsis stays as the fallback
// (one word wider than the box). The full text stays the box's title (on
// hover) and, where given, the accessible name of `named`.
//
// fitWords(node, text): once, now (the theme gallery's descriptions refit
// themselves, theme-gallery.js).
// keepFitting(node, text, opts): the same, and again whenever the box
// changes size (a resize, a phone's band opening, a font or theme), by a
// ResizeObserver, in the next frame. Calling it again with the
// same text costs nothing, so a render may call it every time. opts:
//   named   an element whose aria-label carries the full text while it is
//           cut (a heading or button the cut text names)
//   label   that aria-label (default: the full text)
import { ui } from "/core.js";

export var ELLIPSIS = "…";

function cut(words, n) { return words.slice(0, n).join(" ").replace(/[\s,;:.(–—-]+$/, "") + ELLIPSIS; }

function fits(node) {
  return node.scrollHeight <= node.clientHeight + 1 && node.scrollWidth <= node.clientWidth + 1;
}

// true when the text had to be cut.
export function fitWords(node, text) {
  text = String(text == null ? "" : text);
  if (node.textContent !== text) node.textContent = text;
  if (!node.clientWidth || fits(node)) return false;
  var words = text.trim().split(/\s+/);
  if (words.length < 2) return false;   // one word: the CSS fallback
  var lo = 1, hi = words.length - 1;
  while (lo < hi) {
    var mid = Math.ceil((lo + hi) / 2);
    node.textContent = cut(words, mid);
    if (fits(node)) lo = mid; else hi = mid - 1;
  }
  node.textContent = cut(words, lo);
  return true;
}

var kept = new WeakMap(), observer = null, due = new Set(), frame = 0;

function apply(node) {
  var k = kept.get(node);
  if (!k) return;
  var cutNow = fitWords(node, k.text);
  k.shown = node.textContent;
  if (cutNow) { if (node.title !== k.text) node.title = k.text; }
  else if (node.title === k.text) node.removeAttribute("title");
  if (k.named) {
    var want = cutNow ? k.label : null;
    if (want === null) { if (k.named.getAttribute("aria-label") === k.label) k.named.removeAttribute("aria-label"); }
    else if (k.named.getAttribute("aria-label") !== want) k.named.setAttribute("aria-label", want);
  }
}

function observe(node) {
  if (!window.ResizeObserver) return;
  if (!observer) {
    // Refit in the next frame, not in the callback: a box that changes
    // its own size there makes the browser report a ResizeObserver loop.
    observer = new ResizeObserver(function (entries) {
      entries.forEach(function (e) {
        var n = e.target;
        if (!n.isConnected || !kept.has(n)) { observer.unobserve(n); due.delete(n); return; }
        due.add(n);
      });
      if (due.size && !frame) frame = requestAnimationFrame(function () {
        frame = 0;
        var list = Array.from(due);
        due.clear();
        list.forEach(function (n) { if (n.isConnected) apply(n); });
      });
    });
  }
  observer.observe(node);
}

export function keepFitting(node, text, opts) {
  if (!node) return;
  opts = opts || {};
  text = String(text == null ? "" : text);
  var k = kept.get(node);
  if (k && k.text === text && k.named === (opts.named || null) && k.label === (opts.label || text) &&
      node.textContent === k.shown) return;
  if (!k) observe(node);
  kept.set(node, { text: text, shown: null, named: opts.named || null, label: opts.label || text });
  apply(node);
}

// For modules that are also run outside the page (sprint.js, sprint-updates.js:
// tests load them with only core.js stubbed).
ui.keepFitting = keepFitting;
