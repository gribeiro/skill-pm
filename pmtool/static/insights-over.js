// PM local board: the Insights cycle-time chart's "above the axis" marks (a
// task far slower than the rest): an arrow at the top of its sprint's band
// with its time beside it. At phone width the bands are narrower than the
// labels, so the labels are laid out together (overLayout) instead of each
// one at the right of its arrow:
//   - one arrow per band: the band's largest value above the axis (the
//     others are in the mark's name, its tooltip and the table);
//   - a label goes right of its arrow, else left of it, else (no room
//     either side) it is left out and the arrow stays;
//   - a label never runs into another label, another arrow or past the
//     plot's ends.
// No imports: insights-charts.js passes its svg() and the text of each value.

var ARROW = 5;     // half the arrow's width, px
var GAP = 2;       // from the arrow to its label, and between labels, px
var CHAR = 6.5;    // px per character of the label, roughly (--text-2xs)

// items: [{cx, v, text, g}] in any order; width: the plot's width. Returns
// one entry per band, sorted by cx: {cx, v, text, g, x, anchor} with anchor
// "start" (x is the label's left end), "end" (its right end) or null (no
// label).
export function overLayout(items, width, charW) {
  var cw = charW || CHAR, byCx = {};
  items.forEach(function (it) {
    var k = String(it.cx);
    if (!byCx[k] || it.v > byCx[k].v) byCx[k] = it;
  });
  var list = Object.keys(byCx).map(function (k) { return byCx[k]; })
    .sort(function (a, b) { return a.cx - b.cx; });
  var used = -Infinity;   // the right end of what is drawn so far
  return list.map(function (it, i) {
    var w = String(it.text).length * cw, out = Object.assign({}, it, { x: null, anchor: null });
    var next = i + 1 < list.length ? list[i + 1].cx - ARROW - GAP : width;
    var left = Math.max(used + GAP, 0);
    if (it.cx + ARROW + GAP + w <= next) {
      out.x = it.cx + ARROW + GAP;
      out.anchor = "start";
    } else if (it.cx - ARROW - GAP - w >= left) {
      out.x = it.cx - ARROW - GAP;
      out.anchor = "end";
    }
    used = out.anchor === "start" ? out.x + w : it.cx + ARROW;
    return out;
  });
}

// Draws the arrows and the labels overLayout keeps into each item's mark.
export function drawOver(items, width, svg) {
  overLayout(items, width).forEach(function (o) {
    o.g.append(svg("path", { class: "over", d: "M" + o.cx + " 2l" + ARROW + " 8h-" + 2 * ARROW + "z" }));
    if (o.anchor) o.g.append(svg("text", { class: "over-val", x: o.x, y: 10, "text-anchor": o.anchor }, o.text));
  });
}
