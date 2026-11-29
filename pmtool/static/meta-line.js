// PM local board: a meta line (docs/design/direction.md, Meta lines; the
// look is .meta-line in css/002-chips.css): facts about a thing side by
// side, apart by a gap, never joined with " · ". Each fact is its own
// element; between two facts sits a visually hidden ", " (.sr-only), so a
// screen reader, the accessible name of a control holding the line and
// textContent all read "12 waiting on you, 3 unread" and not
// "12 waiting on you3 unread".
//   metaLine(bits, cls, tag)  a new .meta-line element (a span by default)
//   fillMeta(box, bits)       (re)fill `box`; a no-op when the facts are the
//                             same as last time, so a poll never rebuilds it
//   metaGap()                 the separator for a line in text flow
// A bit is a string (wrapped in a span), a node, or empty (left out).
import { el } from "/core.js";

function key(bits) {
  return bits.map(function (b) { return typeof b === "string" ? b : b && b.textContent; }).join("\n");
}

export function metaSep() { return el("span", "sr-only meta-sep", ", "); }

// The same separator for a line in text flow (not a flex .meta-line): a
// --space-3 gap whose ", " is sized to 0 (css/820-page-head.css .meta-gap).
export function metaGap() { return el("span", "meta-gap", ", "); }

export function fillMeta(box, bits) {
  bits = (bits || []).filter(function (b) { return b !== null && b !== undefined && b !== ""; });
  var k = key(bits);
  if (box.dataset.facts === k && box.childNodes.length) return box;
  box.dataset.facts = k;
  var out = [];
  bits.forEach(function (b, i) {
    if (i) out.push(metaSep());
    out.push(typeof b === "string" ? el("span", null, b) : b);
  });
  box.replaceChildren.apply(box, out);
  return box;
}

export function metaLine(bits, cls, tag) {
  return fillMeta(el(tag || "span", "meta-line" + (cls ? " " + cls : "")), bits);
}
