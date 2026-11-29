// Trends for the Insights mock (docs/design/insights-2.md, section 5): a small
// chart only where an insight's claim is about change or comparison, drawn
// beside the claim, never on its own. Four forms, all bars from a zero
// baseline, one scale per chart, at most two series plus outcome parts:
//   rows   small multiples on one shared scale (two measures, same unit)
//   stack  stacked bars per round (a part and the rest)
//   split  two horizontal bars of parts (a composition, compared)
//   bars   a few bars with their values (a level that did not move)
// Each bar has a native tooltip; the figure has a text label; the receipt it
// cites holds the numbers as text (the table view).
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  function s(tag, a, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in a) e.setAttribute(k, a[k]);
    if (text != null) e.textContent = text;
    return e;
  }
  function tip(node, text) { node.append(s("title", {}, text)); return node; }
  function fmt(v) { return Math.round(v * 10) / 10; }
  var W = 248, GAP = 2;
  var WORD = { worked: "worked", partly: "partly worked", failed: "failed", none: "no outcome" };

  function key(items) {
    var ul = document.createElement("ul");
    ul.className = "trend-key";
    items.forEach(function (it) {
      var li = document.createElement("li"), i = document.createElement("i");
      i.className = "tk-" + it[0];
      li.append(i, it[1]);
      ul.append(li);
    });
    return ul;
  }

  function rows(t) {
    var n = t.x.length, bw = (W - GAP * (n - 1)) / n, RH = 40, LH = 16, RG = 14;
    var max = Math.max.apply(null, t.rows.map(function (r) { return Math.max.apply(null, r.values); }));
    var H = t.rows.length * (RH + LH + RG) - RG + 16, g = s("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true", focusable: "false" });
    t.rows.forEach(function (r, ri) {
      var top = ri * (RH + LH + RG);
      g.append(s("text", { x: 0, y: top + 11 }, r.label));
      var base = top + LH + RH;
      r.values.forEach(function (v, i) {
        var h = Math.max(v > 0 ? 2 : 0, RH * v / max), x = i * (bw + GAP);
        tip(g.appendChild(s("rect", { x: x, y: base - h, width: bw, height: h, rx: 2, "class": "tk-" + r.tone })), t.x[i] + ": " + fmt(v) + " " + r.label.toLowerCase());
        if (i === r.values.length - 1 || v === max) g.append(s("text", { x: x + bw / 2, y: base - h - 3, "text-anchor": "middle", "class": "tk-val" }, fmt(v)));
      });
      g.append(s("line", { x1: 0, x2: W, y1: base + .5, y2: base + .5, "class": "tk-base" }));
    });
    t.x.forEach(function (l, i) { if (i === 0 || i === n - 1 || n <= 5) g.append(s("text", { x: i * (bw + GAP) + bw / 2, y: H - 2, "text-anchor": "middle" }, l)); });
    return [g, null, t.rows.map(function (r) { return r.label + ": " + r.values.map(function (v, i) { return t.x[i] + " " + fmt(v); }).join(", "); }).join(". ")];
  }

  function stack(t) {
    var n = t.x.length, bw = (W - GAP * (n - 1)) / n - 6, RH = 92, H = RH + 34;
    var tot = t.x.map(function (_, i) { return t.series.reduce(function (a, se) { return a + se.values[i]; }, 0); });
    var max = Math.max.apply(null, tot), g = s("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true", focusable: "false" });
    t.x.forEach(function (l, i) {
      var x = i * ((W - GAP * (n - 1)) / n + GAP) + 3, y = RH + 16;
      t.series.forEach(function (se) {
        var h = RH * se.values[i] / max;
        y -= h;
        tip(g.appendChild(s("rect", { x: x, y: y + GAP / 2, width: bw, height: Math.max(0, h - GAP), rx: 2, "class": "tk-" + se.tone })), l + ": " + se.values[i] + " " + se.label.toLowerCase());
      });
      g.append(s("text", { x: x + bw / 2, y: y - 3, "text-anchor": "middle", "class": "tk-val" }, t.series[0].values[i] + "/" + tot[i]));
      g.append(s("text", { x: x + bw / 2, y: H - 2, "text-anchor": "middle" }, l));
    });
    g.append(s("line", { x1: 0, x2: W, y1: RH + 16.5, y2: RH + 16.5, "class": "tk-base" }));
    return [g, key(t.series.map(function (se) { return [se.tone, se.label]; })),
      t.x.map(function (l, i) { return l + ": " + t.series.map(function (se) { return se.values[i] + " " + se.label.toLowerCase(); }).join(", "); }).join(". ")];
  }

  function split(t) {
    var BH = 14, RH = 40, H = t.bars.length * RH, g = s("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true", focusable: "false" });
    var max = Math.max.apply(null, t.bars.map(function (b) { return b.parts.reduce(function (a, p) { return a + p[1]; }, 0); }));
    var seen = {};
    t.bars.forEach(function (b, bi) {
      var top = bi * RH, total = b.parts.reduce(function (a, p) { return a + p[1]; }, 0), x = 0;
      g.append(s("text", { x: 0, y: top + 11 }, b.label + " (" + total + ")"));
      b.parts.forEach(function (p) {
        var w = W * p[1] / max;
        seen[p[0]] = true;
        tip(g.appendChild(s("rect", { x: x, y: top + 16, width: Math.max(1, w - GAP), height: BH, rx: 2, "class": "tk-" + p[0] })), b.label + ": " + p[1] + " " + WORD[p[0]]);
        if (w > 18) g.append(s("text", { x: x + 4, y: top + 27, "class": "tk-in" }, p[1]));
        x += w;
      });
    });
    g.querySelectorAll(".tk-in").forEach(function (e) { e.setAttribute("style", "fill: var(--card)"); });
    return [g, key(["worked", "partly", "failed", "none"].filter(function (k) { return seen[k]; }).map(function (k) { return [k, WORD[k]]; })),
      t.bars.map(function (b) { return b.label + ": " + b.parts.map(function (p) { return p[1] + " " + WORD[p[0]]; }).join(", "); }).join(". ")];
  }

  function bars(t) {
    var n = t.values.length, bw = 52, gap = (W - n * bw) / (n - 1), RH = 72, H = RH + 18;
    var g = s("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true", focusable: "false" });
    t.values.forEach(function (v, i) {
      var h = RH * v / 100, x = i * (bw + gap);
      tip(g.appendChild(s("rect", { x: x, y: H - h, width: bw, height: h, rx: 2, "class": "tk-strong" })), t.x[i] + ": " + v + t.unit + " of " + t.n[i] + " merges");
      g.append(s("text", { x: x + bw / 2, y: H - h - 4, "text-anchor": "middle", "class": "tk-val" }, Math.round(v) + t.unit));
    });
    g.append(s("line", { x1: 0, x2: W, y1: H - .5, y2: H - .5, "class": "tk-base" }));
    var ol = document.createElement("ol");
    ol.className = "trend-key";
    ol.style.justifyContent = "space-between";
    t.x.forEach(function (l, i) { var li = document.createElement("li"); li.style.maxWidth = "33%"; li.textContent = l + " (" + t.n[i] + ")"; ol.append(li); });
    return [g, ol, t.x.map(function (l, i) { return l + ": " + t.values[i] + t.unit + " of " + t.n[i]; }).join(". ")];
  }

  window.drawTrend = function (t) {
    var made = { rows: rows, stack: stack, split: split, bars: bars }[t.type](t);
    var fig = document.createElement("figure");
    fig.className = "trend";
    var cap = document.createElement("figcaption");
    cap.textContent = t.caption;
    var box = document.createElement("div");
    box.setAttribute("role", "img");
    box.setAttribute("aria-label", t.caption + ". " + made[2] + ".");
    box.append(made[0]);
    fig.append(cap, box);
    if (made[1]) fig.append(made[1]);
    return fig;
  };
})();
