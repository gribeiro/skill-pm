// PM local board: the Insights page's charts, inline SVG built with DOM calls
// (the burn-up's approach: no library, no HTML strings), drawn at the box's real
// width so text and markers keep their size. Every chart is a panel with a
// one-sentence finding, the figure (or the numbers when there are too few
// values to chart, insights-geom.js CHART_MIN), and a "Show table" button for
// the data table. The marks of a figure are one Tab stop: arrow keys move
// between them, and each one's value shows in a tooltip on focus or hover
// and is its accessible name. Series differ by pattern and label, not by
// colour alone.
import { el } from "/core.js";
import { CHART_MIN, bands, cycleTop, dur, durShort, pct, spreadForm, spreadText, ticks, yScale } from "/insights-geom.js";
import { drawOver } from "/insights-over.js";

var NS = "http://www.w3.org/2000/svg";
var H = 168, LEFT = 44, BOTTOM = 34, TOP = 14;
var uid = 0, tip = null;

export function svg(tag, attrs, text) {
  var n = document.createElementNS(NS, tag);
  Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
  if (text !== undefined) n.textContent = String(text);
  return n;
}

// The patterns marks use besides their colour (ids are unique per figure).
var PATTERNS = {
  hatch: function (p) { p.append(svg("path", { d: "M-1 1l2-2M0 6l6-6M5 7l2-2", class: "pat-line" })); },
  dots: function (p) { p.append(svg("circle", { cx: "3", cy: "3", r: "1.1", class: "pat-dot" })); },
  cross: function (p) { p.append(svg("path", { d: "M0 0l6 6M6 0l-6 6", class: "pat-line" })); }
};

function defs(root) {
  var id = "ins" + (++uid), d = svg("defs");
  Object.keys(PATTERNS).forEach(function (k) {
    var p = svg("pattern", { id: id + "-" + k, width: "6", height: "6", patternUnits: "userSpaceOnUse" });
    PATTERNS[k](p);
    d.append(p);
  });
  root.append(d);
  return function (k) { return "url(#" + id + "-" + k + ")"; };
}

// A filled mark with its role class and, if any, a pattern on top.
function fillRect(g, attrs, cls, pat, url) {
  g.append(svg("rect", Object.assign({ class: "mark " + cls }, attrs)));
  if (pat) g.append(svg("rect", Object.assign({ class: "pat", fill: url(pat) }, attrs)));
}

// ------------------------------------------------------------ panel

// spec: {id, title, finding, figure: fn(width) -> node | null, numbers: node
// | null, table: {caption, head, rows}, note}
export function panel(spec) {
  var sec = el("section", "ins-panel");
  sec.dataset.chart = spec.id;
  var h = el("h3", "ins-title", spec.title);
  h.id = "ins-" + spec.id + "-h";
  sec.setAttribute("aria-labelledby", h.id);
  var finding = el("p", "ins-finding", spec.finding);
  finding.id = "ins-" + spec.id + "-f";
  sec.append(h, finding);
  var fig = el("div", "ins-figure");
  sec.append(fig);
  if (spec.figure) {
    fig.dataset.draw = "1";
    sec._draw = function () {
      var w = Math.max(240, Math.floor(fig.clientWidth || 0));
      if (fig._w === w) return;
      fig._w = w;
      var node = spec.figure(w);
      if (node.tagName === "svg") {
        node.setAttribute("role", "group");
        node.setAttribute("aria-labelledby", h.id);
        node.setAttribute("aria-describedby", finding.id);
      }
      fig.replaceChildren(node);
    };
  } else if (spec.numbers) {
    fig.append(spec.numbers);
  } else {
    fig.hidden = true;
  }
  if (spec.note) sec.append(el("p", "ins-note", spec.note));
  if (spec.table && spec.table.rows.length) {
    var btn = el("button", "link ins-table-toggle", "Show table");
    btn.type = "button";
    var box = el("div", "ins-table-wrap");
    box.id = "ins-" + spec.id + "-t";
    box.hidden = true;
    box.append(table(spec.table));
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", box.id);
    btn.addEventListener("click", function () {
      box.hidden = !box.hidden;
      btn.setAttribute("aria-expanded", String(!box.hidden));
      btn.textContent = box.hidden ? "Show table" : "Hide table";
    });
    sec.append(btn, box);
  }
  return sec;
}

export function table(t) {
  var tb = el("table", "ins-table");
  tb.append(el("caption", "sr-only", t.caption));
  var thead = el("thead"), tr = el("tr");
  t.head.forEach(function (c, i) {
    var th = el("th", i ? "num" : null, c);
    th.scope = "col";
    tr.append(th);
  });
  thead.append(tr);
  var body = el("tbody");
  t.rows.forEach(function (r) {
    var row = el("tr");
    r.forEach(function (c, i) {
      var cell = el(i ? "td" : "th", i ? "num" : null, c);
      if (!i) cell.scope = "row";
      row.append(cell);
    });
    body.append(row);
  });
  tb.append(thead, body);
  return tb;
}

// "When there are too few values": a short list of label: value.
export function numbers(pairs) {
  var dl = el("dl", "ins-numbers");
  pairs.forEach(function (p) { dl.append(el("dt", null, p[0]), el("dd", null, p[1])); });
  return dl;
}

// ------------------------------------------------------------ marks: focus and tooltip

function showTip(node) {
  if (!tip) {
    tip = el("div", "ins-tip");
    tip.setAttribute("aria-hidden", "true"); // the mark's own name says it
    document.body.append(tip);
  }
  tip.textContent = node.getAttribute("aria-label");
  tip.hidden = false;
  var r = node.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight;
  var x = Math.min(Math.max(8, r.left + r.width / 2 - tw / 2), window.innerWidth - tw - 8);
  var y = r.top - th - 6 < 8 ? r.bottom + 6 : r.top - th - 6;
  tip.style.left = Math.round(x + window.scrollX) + "px";
  tip.style.top = Math.round(y + window.scrollY) + "px";
}

export function hideTip() { if (tip) tip.hidden = true; }

// A focusable mark: one Tab stop per figure (the first mark), arrows move.
function mark(g, label) {
  g.setAttribute("class", ((g.getAttribute("class") || "") + " ins-mark").trim());
  g.setAttribute("role", "img");
  g.setAttribute("aria-label", label);
  g.setAttribute("tabindex", "-1");
  g.addEventListener("focus", function () { showTip(g); });
  g.addEventListener("blur", hideTip);
  g.addEventListener("mouseenter", function () { showTip(g); });
  g.addEventListener("mouseleave", function () { if (document.activeElement !== g) hideTip(); });
  return g;
}

function rove(root) {
  var marks = Array.prototype.slice.call(root.querySelectorAll(".ins-mark"));
  if (!marks.length) return;
  marks[0].setAttribute("tabindex", "0");
  root.addEventListener("keydown", function (e) {
    var i = marks.indexOf(e.target);
    if (i < 0) return;
    var j = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: marks.length - 1 }[e.key];
    if (j === undefined) return;
    e.preventDefault();
    j = Math.max(0, Math.min(marks.length - 1, j));
    marks[i].setAttribute("tabindex", "-1");
    marks[j].setAttribute("tabindex", "0");
    marks[j].focus();
  });
}

// ------------------------------------------------------------ sprint charts (x = sprints)

// "Sprint 10" -> "10" under an axis titled "Sprint"; other names cut short.
export function sprintTick(name) {
  var m = /^sprint\s+(\S+)$/i.exec(name || "");
  if (m) return m[1];
  return name.length > 8 ? name.slice(0, 7) + "…" : name;
}

// The ticks of one axis: as sprintTick(), after dropping the leading words
// every name shares ("History 1", "History 2" -> "1", "2"); a name cut short
// keeps its end when its start would read like another's. Each mark's
// accessible name and tooltip still carry the full name.
export function sprintTicks(names) {
  var words = names.map(function (n) { return String(n || "").split(/\s+/); });
  var k = 0;
  while (names.length > 1 && words.every(function (w) { return w.length > k + 1 && w[k].toLowerCase() === words[0][k].toLowerCase(); })) k++;
  var rest = words.map(function (w, i) { return k ? w.slice(k).join(" ") : String(names[i] || ""); });
  var ticks = rest.map(sprintTick);
  return ticks.map(function (t, i) {
    if (!/…$/.test(t) || ticks.indexOf(t) === ticks.lastIndexOf(t)) return t;
    var end = /\S+$/.exec(rest[i])[0];   // "History 12" -> "Hist… 12"
    return end.length <= 5 && end.length < rest[i].length ? rest[i].slice(0, 6 - end.length) + "… " + end : "…" + rest[i].slice(-7);
  });
}

var TICK_CH = 6.5;   // px per character of an axis label, roughly (--text-2xs)

// kind: "time" (durations), "count" or "rate" (0..1).
function frame(w, sprints, top, kind, note) {
  var time = kind === "time";
  var root = svg("svg", { width: w, height: H + BOTTOM, viewBox: "0 0 " + w + " " + (H + BOTTOM), class: "ins-svg" });
  var url = defs(root);
  var t = kind === "rate" ? { top: 1, ticks: [0, 0.25, 0.5, 0.75, 1] } : ticks(top, 4, time), y = yScale(t.top, H, TOP), b = bands(sprints.length, w - LEFT);
  var grid = svg("g", { class: "axis", "aria-hidden": "true" });
  t.ticks.forEach(function (v) {
    grid.append(svg("path", { class: v ? "grid" : "base", d: "M" + LEFT + " " + y(v) + "H" + w }));
    grid.append(svg("text", { x: LEFT - 6, y: y(v) + 4, "text-anchor": "end" }, time ? durShort(v) : kind === "rate" ? pct(v) : v));
  });
  // Label every sprint when the widest label fits its band, else every
  // so many; a label at either end is kept inside the chart (not clipped).
  var labels = sprintTicks(sprints.map(function (s) { return s.name; }));
  var widest = Math.max.apply(null, labels.map(function (l) { return l.length * TICK_CH + 8; }).concat([26]));
  var every = Math.max(1, Math.ceil(widest / b.step));
  var last = sprints.length - 1, next = Infinity, nextHalf = 0, shown = {};
  for (var i = last; i >= 0; i--) {   // from the end: the last one always shows
    if (i % every && i !== last) continue;
    var half = labels[i].length * TICK_CH / 2, x = Math.min(Math.max(LEFT + b.mid(i), half + 1), w - half - 1);
    if (x + half + 4 > next - nextHalf) continue;
    shown[i] = x;
    next = x;
    nextHalf = half;
  }
  sprints.forEach(function (s, i) {
    if (!(i in shown)) return;
    grid.append(svg("text", { x: shown[i], y: H + 14, "text-anchor": "middle" }, labels[i]));
    if (note) grid.append(svg("text", { x: LEFT + b.mid(i), y: H + 28, "text-anchor": "middle", class: "n" }, note(s)));
  });
  root.append(grid);
  var plot = svg("g", { transform: "translate(" + LEFT + " 0)" });
  root.append(plot);
  return { root: root, plot: plot, y: y, b: b, url: url, top: t.top };
}

export function cycleFigure(sprints) {
  return function (w) {
    var f = frame(w, sprints, cycleTop(sprints.map(function (s) { return s.cycle; })), "time",
                  function (s) { return "n=" + s.cycle.n; });
    // Above the axis (a task far slower than the rest): an arrow with its time (insights-over.js).
    var overs = [], over = function (g, cx, v) { overs.push({ g: g, cx: cx, v: v, text: durShort(v) }); };
    var y = function (v) { return f.y(Math.min(v, f.top)); };
    sprints.forEach(function (s, i) {
      var c = s.cycle, form = spreadForm(c), g = mark(svg("g"), s.name + ": " + spreadText(c));
      var cx = f.b.mid(i), half = Math.min(14, f.b.band / 2);
      if (form === "box") {
        var capped = c.max > f.top;
        g.append(svg("path", { class: "whisker", d: "M" + cx + " " + y(c.min) + "V" + y(c.q1) + "M" + cx + " " + y(c.q3) + "V" + y(c.max) +
                                                    "M" + (cx - half / 2) + " " + y(c.min) + "h" + half +
                                                    (capped ? "" : "M" + (cx - half / 2) + " " + y(c.max) + "h" + half) }));
        g.append(svg("rect", { class: "box", x: cx - half, y: y(c.q3), width: 2 * half, height: Math.max(1, y(c.q1) - y(c.q3)) }));
        g.append(svg("path", { class: "median", d: "M" + (cx - half) + " " + y(c.median) + "h" + 2 * half }));
        if (capped) over(g, cx, c.max);
      } else if (form === "dots") {
        var vals = c.n === 1 ? [c.median] : c.n === 2 ? [c.min, c.max] : [c.min, c.median, c.max];
        vals.forEach(function (v) {
          if (v > f.top) over(g, cx, v);
          else g.append(svg("circle", { class: "dot", cx: cx, cy: f.y(v), r: 4 }));
        });
      } else {
        g.append(svg("text", { class: "none", x: cx, y: H - 6, "text-anchor": "middle" }, "–"));
      }
      g.append(svg("rect", { class: "hit", x: f.b.x(i), y: 0, width: f.b.band, height: H }));
      f.plot.append(g);
    });
    drawOver(overs, w - LEFT, svg);
    rove(f.root);
    return f.root;
  };
}

export var PRI = [["P0", "p0", null], ["P1", "p1", "hatch"], ["P2", "p2", "dots"]];

export function throughputFigure(sprints) {
  return function (w) {
    var top = Math.max.apply(null, sprints.map(function (s) { return s.done; }).concat([1]));
    var f = frame(w, sprints, top, "count", null);
    sprints.forEach(function (s, i) {
      var parts = PRI.map(function (p) { return p[0] + " " + s.done_by_priority[p[0]]; }).join(", ");
      var g = mark(svg("g"), s.name + ": " + s.done + " done (" + parts + ")");
      var x = f.b.x(i), bw = Math.min(f.b.band, 36), off = (f.b.band - bw) / 2, at = 0;
      PRI.forEach(function (p) {
        var v = s.done_by_priority[p[0]];
        if (!v) return;
        var y0 = f.y(at), y1 = f.y(at + v);
        fillRect(g, { x: x + off, y: y1, width: bw, height: Math.max(1, y0 - y1 - 1) }, p[1], p[2], f.url);
        at += v;
      });
      g.append(svg("text", { class: "val", x: f.b.mid(i), y: f.y(s.done) - 4, "text-anchor": "middle" }, s.done));
      g.append(svg("rect", { class: "hit", x: x, y: 0, width: f.b.band, height: H }));
      f.plot.append(g);
    });
    rove(f.root);
    return f.root;
  };
}

// A rate per sprint (0..1) as points joined by a line; sprints with fewer than
// CHART_MIN values get no point, only their n under the axis.
export function rateFigure(sprints, get, what) {
  return function (w) {
    var f = frame(w, sprints, 1, "rate", function (s) { return "n=" + get(s).n; });
    var pts = [];
    sprints.forEach(function (s, i) {
      var r = get(s), g = mark(svg("g"), s.name + ": " + (r.n >= CHART_MIN ? pct(r.rate) + " " + what + " (" + r.ok + " of " + r.n + ")"
                                                                       : r.n + " task" + (r.n === 1 ? "" : "s") + ", too few to chart"));
      if (r.n >= CHART_MIN) {
        pts.push([f.b.mid(i), f.y(r.rate)]);
        g.append(svg("circle", { class: "point", cx: f.b.mid(i), cy: f.y(r.rate), r: 4.5 }));
      } else {
        g.append(svg("text", { class: "none", x: f.b.mid(i), y: H - 6, "text-anchor": "middle" }, "·"));
      }
      g.append(svg("rect", { class: "hit", x: f.b.x(i), y: 0, width: f.b.band, height: H }));
      f.plot.append(g);
    });
    if (pts.length > 1) {
      f.plot.prepend(svg("path", { class: "rate-line", d: pts.map(function (p, k) { return (k ? "L" : "M") + p[0] + " " + p[1]; }).join("") }));
    }
    rove(f.root);
    return f.root;
  };
}

export function countFigure(sprints, get, label) {
  return function (w) {
    var top = Math.max.apply(null, sprints.map(get).concat([1]));
    var f = frame(w, sprints, top, "count", null);
    sprints.forEach(function (s, i) {
      var v = get(s), g = mark(svg("g"), s.name + ": " + label(s));
      var bw = Math.min(f.b.band, 36), x = f.b.x(i) + (f.b.band - bw) / 2;
      if (v) g.append(svg("rect", { class: "mark neutral", x: x, y: f.y(v), width: bw, height: Math.max(1, f.y(0) - f.y(v)) }));
      g.append(svg("text", { class: "val", x: f.b.mid(i), y: f.y(v) - 4, "text-anchor": "middle" }, v));
      g.append(svg("rect", { class: "hit", x: f.b.x(i), y: 0, width: f.b.band, height: H }));
      f.plot.append(g);
    });
    rove(f.root);
    return f.root;
  };
}

// ------------------------------------------------------------ horizontal bars (one row per thing)

// rows: [{label, parts: [{key, value}], total, text}]; kinds: {key: [cls,
// pattern]}; fmt(value) for the end label.
export function barsFigure(rows, kinds, fmt) {
  return function (w) {
    var ROW = 40, root = svg("svg", { width: w, height: rows.length * ROW + 4, class: "ins-svg ins-hbars" });
    var url = defs(root);
    var top = Math.max.apply(null, rows.map(function (r) { return r.total; }).concat([1]));
    var endRoom = 64, scale = (w - endRoom) / top;
    rows.forEach(function (r, i) {
      var y = i * ROW, g = mark(svg("g"), r.text);
      g.append(svg("text", { class: "row-label", x: 0, y: y + 13 }, r.label));
      var at = 0;
      r.parts.forEach(function (p) {
        if (!p.value) return;
        var k = kinds[p.key], bw = p.value * scale;
        fillRect(g, { x: +(at * scale).toFixed(1), y: y + 19, width: Math.max(1, bw - 1).toFixed(1), height: 14 }, k[0], k[1], url);
        at += p.value;
      });
      g.append(svg("text", { class: "val", x: +(at * scale + 6).toFixed(1), y: y + 30 }, fmt(r.total)));
      g.append(svg("rect", { class: "hit", x: 0, y: y, width: w, height: ROW }));
      root.append(g);
    });
    rove(root);
    return root;
  };
}

// A legend: [{label, cls, pattern}], each with a sample of its fill.
export function legend(items) {
  var ul = el("ul", "ins-legend");
  items.forEach(function (it) {
    var li = el("li"), s = svg("svg", { width: "14", height: "14", viewBox: "0 0 14 14", "aria-hidden": "true", focusable: "false" });
    var url = defs(s);
    if (it.line) s.append(svg("path", { class: it.cls, d: "M0 7H14" }), svg("circle", { class: "point", cx: 7, cy: 7, r: 3.5 }));
    else fillRect(s, { x: 0, y: 0, width: 14, height: 14 }, it.cls, it.pattern, url);
    li.append(s, document.createTextNode(it.label));
    ul.append(li);
  });
  return ul;
}

export { dur };
