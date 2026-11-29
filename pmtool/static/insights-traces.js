// PM local board: a finding's trace (docs/design/insights.md, 2.5), its
// evidence drawn small beside its sentence, from the engine's
// `evidence.trail` (docs/insights.md, "The trail"): one mark per attempt,
// worker run, early stop, bug or task in order, flakes around a fix, or two
// bars for "now against usual". Shapes differ by outcome, so no mark is told
// apart by colour alone; the drawing is hidden from screen readers and its
// label says the same in words.
//   trace(finding) -> [svg, caption, label] or null
import { el, feature } from "/core.js";
import { andList, day, plural } from "/insights-receipts.js";

var NS = "http://www.w3.org/2000/svg", GLYPH = 13, SHOW = 9;
var WORDS = { worked: "worked", failed: "failed", mixed: "partly worked", pending: "no outcome yet",
              unknown: "outcome unknown", ok: "passed", running: "running", abandoned: "abandoned", stop: "stopped" };

function svg(tag, attrs) {
  var e = document.createElementNS(NS, tag);
  for (var k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}

function glyph(g, x, outcome) {
  var cx = x + 5, cy = 8;
  if (outcome === "worked" || outcome === "ok") g.append(svg("circle", { cx: cx, cy: cy, r: 4.5, "class": "t-ok" }));
  else if (outcome === "failed" || outcome === "stop") {
    g.append(svg("path", { d: "M" + (cx - 3.5) + " " + (cy - 3.5) + "l7 7m0 -7l-7 7", "class": "t-fail" }));
  } else if (outcome === "mixed") {
    g.append(svg("circle", { cx: cx, cy: cy, r: 4, "class": "t-mixed" }));
    g.append(svg("path", { d: "M" + cx + " " + (cy - 4) + "a4 4 0 0 0 0 8z", "class": "t-mixed-fill" }));
  } else if (outcome === "abandoned") g.append(svg("path", { d: "M" + (cx - 3.5) + " " + cy + "h7", "class": "t-gone" }));
  else g.append(svg("circle", { cx: cx, cy: cy, r: 4, "class": "t-none" }));
}

function frame(w, h) {
  return svg("svg", { "class": "trace", width: w, height: h || 16, viewBox: "0 0 " + w + " " + (h || 16),
                      "aria-hidden": "true", focusable: "false" });
}

function seconds(s) {
  if (s < 3600) return plural(Math.max(1, Math.round(s / 60)), "minute");
  if (s < 86400 * 1.5) return plural(Math.round(s / 3600), "hour");
  return plural(Math.round(s / 86400), "day");
}
function short(s) { return s < 3600 ? Math.max(1, Math.round(s / 60)) + " min" : s < 129600 ? Math.round(s / 3600) + " h" : Math.round(s / 86400) + " d"; }
function money(v) { return v >= 10 ? "$" + Math.round(v) : "$" + Number(v).toFixed(2); }
function cap1(t) { return t.charAt(0).toUpperCase() + t.slice(1); }

function marks(items, caption, label) {
  var shown = items.slice(-SHOW), s = frame(Math.max(1, shown.length) * GLYPH);
  shown.forEach(function (o, i) { glyph(s, i * GLYPH, o); });
  return [s, caption, label];
}

export function trace(f) {
  var t = f.evidence && f.evidence.trail;
  if (!t || !t.kind) return null;
  var items = t.items || [];
  if (t.kind === "attempts") {
    var o = items.map(function (x) { return x.outcome; });
    var c = plural(o.length, "attempt") + ", oldest first";
    return marks(o, c, cap1(c) + ": " + o.map(function (x) { return WORDS[x] || x; }).join(", ") + ".");
  }
  if (t.kind === "runs") {
    var r = items.map(function (x) { return x.outcome; });
    return marks(r, plural(r.length, "worker run"),
      cap1(plural(r.length, "worker run")) + ", oldest first: " + r.map(function (x) { return WORDS[x] || x; }).join(", ") + ".");
  }
  if (t.kind === "stops") {
    var st = items.map(function () { return "stop"; });
    return marks(st, plural(st.length, "early stop"), plural(st.length, "early stop") + " in the window.");
  }
  if (t.kind === "tasks") {
    var tk = items.map(function (x) { return x.reworked ? "mixed" : "ok"; });
    var n = items.filter(function (x) { return x.reworked; }).length;
    return marks(tk, n + " of " + items.length + " reworked",
      "Tasks in filing order: " + items.map(function (x) { return x.reworked ? "reworked" : "first pass"; }).join(", ") + ".");
  }
  if (t.kind === "bugs") {
    var shown = items.slice(-SHOW), s = frame(Math.max(1, shown.length) * GLYPH);
    shown.forEach(function (b, i) {
      var cx = i * GLYPH + 5;
      s.append(svg("circle", b.open ? { cx: cx, cy: 8, r: 4, "class": b.priority === "P0" ? "t-open-p0" : "t-open" }
                                    : { cx: cx, cy: 8, r: 4.5, "class": "t-ok" }));
    });
    var open = items.filter(function (b) { return b.open; }).length;
    return [s, plural(items.length, "bug") + ", " + open + " open",
      "Bugs in the order QA filed them: " + items.map(function (b) { return b.open ? (b.priority === "P0" ? "open P0" : "open") : "fixed"; }).join(", ") + "."];
  }
  if (t.kind === "sightings") {
    var from = Date.parse(t.from || items[0]), to = Date.parse(t.to || items[items.length - 1]), W = 118;
    var span = Math.max(1, to - from), sv = frame(124);
    var x = function (d) { return 3 + W * Math.min(1, Math.max(0, (Date.parse(d) - from) / span)); };
    sv.append(svg("line", { x1: 0, x2: 124, y1: 8, y2: 8, "class": "t-track" }));
    var fx = t.fixed ? x(t.fixed.at) : null;
    if (t.fixed) sv.append(svg("line", { x1: fx, x2: fx, y1: 1, y2: 15, "class": "t-fix" }));
    items.forEach(function (d) { sv.append(svg("circle", { cx: x(d), cy: 8, r: 3.5, "class": fx != null && x(d) < fx ? "t-before" : "t-after" })); });
    var after = t.fixed ? items.filter(function (d) { return Date.parse(d) > Date.parse(t.fixed.at); }).length : 0;
    var seen = t.seen || items.length;
    return [sv, t.fixed ? plural(after, "flake") + " after the fix" : plural(seen, "flake"),
      "Flakes on " + andList(items.map(day)) + (t.fixed ? "; fixed on " + day(t.fixed.at) + " by " + t.fixed.task + ", " + plural(after, "flake") + " since." : ".")];
  }
  if (t.kind === "wait" || t.kind === "amount") {
    var max = Math.max(t.now, t.usual) || 1, U = Math.max(3, 124 * t.usual / max), N = Math.max(3, 124 * t.now / max);
    var sw = frame(124, 14), usd = t.unit === "usd";
    sw.append(svg("rect", { x: 0, y: 0, width: N, height: 5, rx: 1, "class": t.on === "you" ? "t-now-you" : "t-now" }));
    sw.append(svg("rect", { x: 0, y: 9, width: U, height: 5, rx: 1, "class": "t-usual" }));
    var now = usd ? money(t.now) : short(t.now), usual = usd ? money(t.usual) : short(t.usual);
    var long = usd ? money(t.now) : seconds(t.now), longUsual = usd ? money(t.usual) : seconds(t.usual);
    return [sw, (t.kind === "wait" ? "Waiting " : "") + now + ", usual " + usual,
      (t.kind === "wait" ? "Waiting " + long + " so far" : long + " this time") + ", against " + longUsual + " usually."];
  }
  return null;
}

// The trace in its box: an image named by its words, the caption beside it.
export function traceBox(f) {
  var tr = trace(f);
  if (!tr) return null;
  var box = el("div", "fnd-trace");
  box.setAttribute("role", "img");
  box.setAttribute("aria-label", tr[2]);
  var cap = el("span", "trace-cap", tr[1]);
  cap.setAttribute("aria-hidden", "true");
  box.append(tr[0], cap);
  return box;
}

feature({ name: "insights-traces", order: 541 });
