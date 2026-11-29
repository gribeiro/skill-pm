// PM local board: an insight's trend (docs/design/insights-2.md, section 6;
// the store's trend shape: docs/insights-store.md, 3.2). A small chart only
// where the insight's claim is about change or comparison, drawn beside the
// claim from the store's data, never on its own. Four forms, all bars from a
// zero baseline, one scale per chart:
//   rows   small multiples on one shared scale (two measures, same unit)
//   stack  stacked bars per round (a part and the rest)
//   split  two horizontal bars of parts (a composition, compared)
//   bars   a few bars with their values (a level that did not move)
// Inline SVG, hidden from screen readers; the figure's text label says every
// value, each bar has a native tooltip, and the receipt the chart cites holds
// the numbers as text. Colours are classes on the board's tokens
// (css/545-insights-2.css).
import { el, feature } from "/core.js";

var NS = "http://www.w3.org/2000/svg";
var W = 248, GAP = 2;
// Split parts named for outcomes take the findings' trace colours.
var WORD = { worked: "worked", partly: "partly worked", failed: "failed", none: "no outcome" };
var TONES = ["strong", "quiet", "partly", "failed"];

function s(tag, a, text) {
  var e = document.createElementNS(NS, tag);
  for (var k in a) e.setAttribute(k, a[k]);
  if (text != null) e.textContent = text;
  return e;
}
function tip(node, text) { node.append(s("title", {}, text)); return node; }
function fmt(v) { return String(Math.round(v * 10) / 10); }
function sum(xs) { return xs.reduce(function (a, b) { return a + b; }, 0); }
function maxOf(xs) { return Math.max.apply(null, xs.concat([0])); }
function frame(H) {
  return s("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true", focusable: "false" });
}
function lower(t) { return String(t).toLowerCase(); }

function key(items, cls) {
  var ul = el("ul", "trend-key" + (cls ? " " + cls : ""));
  items.forEach(function (it) {
    var li = el("li");
    if (it[0]) li.append(el("i", "tk-" + it[0]));
    li.append(it[1]);
    ul.append(li);
  });
  return ul;
}

function tone(v, i) { return v === "strong" || v === "quiet" ? v : TONES[i % TONES.length]; }

function rows(t) {
  var n = t.x.length, bw = (W - GAP * (n - 1)) / n, RH = 40, LH = 16, RG = 14;
  var max = maxOf(t.rows.map(function (r) { return maxOf(r.values); })) || 1;
  var H = t.rows.length * (RH + LH + RG) - RG + 16, g = frame(H);
  t.rows.forEach(function (r, ri) {
    var top = ri * (RH + LH + RG), base = top + LH + RH, rmax = maxOf(r.values);
    g.append(s("text", { x: 0, y: top + 11 }, r.label));
    r.values.forEach(function (v, i) {
      var h = Math.max(v > 0 ? 2 : 0, RH * v / max), x = i * (bw + GAP);
      g.append(tip(s("rect", { x: x, y: base - h, width: bw, height: h, rx: 2, "class": "tk-" + tone(r.tone, ri) }),
        t.x[i] + ": " + fmt(v) + " " + lower(r.label)));
      if (i === n - 1 || (v === rmax && v > 0)) {
        g.append(s("text", { x: x + bw / 2, y: base - h - 3, "text-anchor": "middle", "class": "tk-val" }, fmt(v)));
      }
    });
    g.append(s("line", { x1: 0, x2: W, y1: base + 0.5, y2: base + 0.5, "class": "tk-base" }));
  });
  t.x.forEach(function (l, i) {
    if (i === 0 || i === n - 1 || n <= 5) g.append(s("text", { x: i * (bw + GAP) + bw / 2, y: H - 2, "text-anchor": "middle" }, l));
  });
  return [g, null, t.rows.map(function (r) {
    return r.label + ": " + r.values.map(function (v, i) { return t.x[i] + " " + fmt(v); }).join(", ");
  }).join(". ")];
}

function stack(t) {
  var n = t.x.length, step = (W - GAP * (n - 1)) / n, bw = step - 6, RH = 92, H = RH + 34;
  var tot = t.x.map(function (_, i) { return sum(t.series.map(function (se) { return se.values[i]; })); });
  var max = maxOf(tot) || 1, g = frame(H);
  t.x.forEach(function (l, i) {
    var x = i * (step + GAP) + 3, y = RH + 16;
    t.series.forEach(function (se, si) {
      var h = RH * se.values[i] / max;
      y -= h;
      g.append(tip(s("rect", { x: x, y: y + GAP / 2, width: bw, height: Math.max(0, h - GAP), rx: 2, "class": "tk-" + tone(se.tone, si) }),
        l + ": " + fmt(se.values[i]) + " " + lower(se.label)));
    });
    g.append(s("text", { x: x + bw / 2, y: y - 3, "text-anchor": "middle", "class": "tk-val" }, fmt(t.series[0].values[i]) + "/" + fmt(tot[i])));
    g.append(s("text", { x: x + bw / 2, y: H - 2, "text-anchor": "middle" }, l));
  });
  g.append(s("line", { x1: 0, x2: W, y1: RH + 16.5, y2: RH + 16.5, "class": "tk-base" }));
  return [g, key(t.series.map(function (se, si) { return [tone(se.tone, si), se.label]; })),
    t.x.map(function (l, i) {
      return l + ": " + t.series.map(function (se) { return fmt(se.values[i]) + " " + lower(se.label); }).join(", ");
    }).join(". ")];
}

// A split's parts: outcome names keep their meaning; other names take the
// tones in order of first appearance.
function partTone(name, seen) {
  if (WORD[name]) return name === "worked" ? "worked" : name;
  if (!(name in seen)) seen[name] = TONES[Object.keys(seen).length % TONES.length];
  return seen[name];
}
function partWord(name) { return WORD[name] || name; }

function split(t) {
  var BH = 14, RH = 40, H = t.bars.length * RH, g = frame(H), tones = {}, order = [];
  var max = maxOf(t.bars.map(function (b) { return sum(b.parts.map(function (p) { return p[1]; })); })) || 1;
  t.bars.forEach(function (b, bi) {
    var top = bi * RH, total = sum(b.parts.map(function (p) { return p[1]; })), x = 0;
    g.append(s("text", { x: 0, y: top + 11 }, b.label + " (" + fmt(total) + ")"));
    b.parts.forEach(function (p) {
      var w = W * p[1] / max, tn = partTone(p[0], tones);
      if (order.indexOf(p[0]) < 0) order.push(p[0]);
      g.append(tip(s("rect", { x: x, y: top + 16, width: Math.max(1, w - GAP), height: BH, rx: 2, "class": "tk-" + tn }),
        b.label + ": " + fmt(p[1]) + " " + partWord(p[0])));
      if (w > 18 && (tn === "worked" || tn === "strong")) g.append(s("text", { x: x + 4, y: top + 27, "class": "tk-in" }, fmt(p[1])));
      x += w;
    });
  });
  var named = ["worked", "partly", "failed", "none"].filter(function (k) { return order.indexOf(k) >= 0; });
  var others = order.filter(function (k) { return !WORD[k]; });
  return [g, key(named.concat(others).map(function (k) { return [partTone(k, tones), partWord(k)]; })),
    t.bars.map(function (b) {
      return b.label + ": " + b.parts.map(function (p) { return fmt(p[1]) + " " + partWord(p[0]); }).join(", ");
    }).join(". ")];
}

function bars(t) {
  var n = t.values.length, unit = t.unit || "", pct = unit === "%";
  var bw = Math.min(52, (W - GAP * (n - 1)) / n), gap = n > 1 ? (W - n * bw) / (n - 1) : 0, RH = 72, H = RH + 18, g = frame(H);
  var max = pct ? 100 : (maxOf(t.values) || 1);
  function of(i) { return t.n ? " of " + fmt(t.n[i]) : ""; }
  t.values.forEach(function (v, i) {
    var h = RH * v / max, x = i * (bw + gap);
    g.append(tip(s("rect", { x: x, y: H - h, width: bw, height: h, rx: 2, "class": "tk-strong" }), t.x[i] + ": " + fmt(v) + unit + of(i)));
    g.append(s("text", { x: x + bw / 2, y: H - h - 4, "text-anchor": "middle", "class": "tk-val" }, Math.round(v) + unit));
  });
  g.append(s("line", { x1: 0, x2: W, y1: H - 0.5, y2: H - 0.5, "class": "tk-base" }));
  var labels = key(t.x.map(function (l, i) { return [null, l + (t.n ? " (" + fmt(t.n[i]) + ")" : "")]; }), "trend-x");
  return [g, labels, t.x.map(function (l, i) { return l + ": " + fmt(t.values[i]) + unit + of(i); }).join(". ")];
}

var FORMS = { rows: rows, stack: stack, split: split, bars: bars };

// A <figure>: the caption, the chart (role img, its values as its name) and
// its key; null for a shape this module doesn't know.
export function drawTrend(t) {
  if (!t || !FORMS[t.type]) return null;
  var made;
  try { made = FORMS[t.type](t); } catch (e) { return null; }
  var fig = el("figure", "trend"), box = el("div", "trend-chart");
  box.setAttribute("role", "img");
  box.setAttribute("aria-label", t.caption + ". " + made[2] + ".");
  box.append(made[0]);
  fig.append(el("figcaption", null, t.caption), box);
  if (made[1]) fig.append(made[1]);
  return fig;
}

feature({ name: "insights-trend", order: 541 });
