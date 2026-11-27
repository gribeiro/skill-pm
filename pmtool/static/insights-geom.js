// PM local board: the Insights page's pure helpers (no DOM, no imports, so
// tests run them in Node): number formats, scales and ticks, the geometry of
// each chart and the one-sentence findings. insights-charts.js draws with
// them; insights.js builds the page.

export var CHART_MIN = 3; // fewer values than this: show the numbers, not a chart

// "2h 14m"-style, the same as `pm stats` (runs.js duration()).
export function dur(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  var s = Math.max(0, Math.round(seconds));
  if (s < 60) return s + "s";
  var m = Math.floor(s / 60);
  s %= 60;
  if (m < 60) return s ? m + "m " + s + "s" : m + "m";
  var h = Math.floor(m / 60);
  m %= 60;
  if (h < 24) return h + "h " + m + "m";
  return Math.floor(h / 24) + "d " + (h % 24) + "h";
}

// Coarse duration for axis ticks and sentences: "41m", "2h 5m" (no seconds
// past a minute), and from 48 hours on days: "9d", "2d 12h" (no minutes),
// not "216h".
export function durShort(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  var s = Math.round(seconds);
  if (s < 60) return s + "s";
  var m = Math.round(s / 60);
  if (m < 60) return m + "m";
  var h = Math.floor(m / 60);
  m %= 60;
  if (h >= 48) return h % 24 ? Math.floor(h / 24) + "d " + (h % 24) + "h" : h / 24 + "d";
  return m ? h + "h " + m + "m" : h + "h";
}

export function pct(r) { return r === null || r === undefined ? "–" : Math.round(r * 100) + "%"; }

export function usd(x) { return "$" + (Math.round(x * 100) / 100).toFixed(2); }

// A "nice" step (1, 2 or 5 times a power of ten) giving at most `count`
// intervals up to `max`; durations use minute and hour steps instead.
var TIME_STEPS = [1, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200,
                  10800, 21600, 43200, 86400, 172800, 604800];
export function niceStep(max, count, time) {
  count = count || 4;
  if (!(max > 0)) return 1;
  var raw = max / count;
  if (time) {
    for (var i = 0; i < TIME_STEPS.length; i++) if (TIME_STEPS[i] >= raw) return TIME_STEPS[i];
    return Math.ceil(raw / 604800) * 604800;
  }
  var p = Math.pow(10, Math.floor(Math.log10(raw)));
  var f = raw / p;
  var step = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return Math.max(1, step * p); // counts are whole numbers
}

// Ticks from 0 to the first step at or above max: {top, ticks: [0, s, 2s...]}.
export function ticks(max, count, time) {
  var step = niceStep(max, count, time);
  var top = Math.max(step, Math.ceil((max || 0) / step) * step);
  var out = [];
  for (var v = 0; v <= top + 1e-9; v += step) out.push(+v.toFixed(6));
  return { top: top, step: step, ticks: out };
}

// A linear scale from [0, top] to [bottom, topPx] (SVG y grows down).
export function yScale(top, height, pad) {
  pad = pad || 0;
  return function (v) { return +(height - (Math.max(0, v) / (top || 1)) * (height - pad)).toFixed(1); };
}

// Band layout for n categories over width w: {step, band, x(i) (band start),
// mid(i)}; `gap` is the share of a step left empty.
export function bands(n, w, gap) {
  gap = gap === undefined ? 0.35 : gap;
  var step = n ? w / n : w, band = step * (1 - gap);
  return { step: step, band: band,
           x: function (i) { return +(i * step + (step - band) / 2).toFixed(1); },
           mid: function (i) { return +(i * step + step / 2).toFixed(1); } };
}

// Stacked segments of one bar: values in order -> [{key, from, to}] in
// value units (zero values are left out).
export function stack(parts) {
  var out = [], at = 0;
  parts.forEach(function (p) {
    if (!p.value) return;
    out.push({ key: p.key, from: at, to: at + p.value, value: p.value });
    at += p.value;
  });
  return out;
}

// What a spread {n, min, q1, median, q3, max} is drawn as: "none" (n = 0),
// "dots" (fewer than CHART_MIN values, or no quartiles: each value shown),
// or "box".
export function spreadForm(c) {
  if (!c || !c.n) return "none";
  if (c.n < CHART_MIN || c.q1 === null || c.q1 === undefined) return "dots";
  return "box";
}

// The cycle-time axis' top, so one very slow task doesn't squash every box:
// the highest of each sprint's upper fence (the middle half's top plus 1.5
// times its height, for a box; the median, for dots), unless the slowest
// task is within 1.5 times that, when the axis simply reaches it. Marks
// above the axis are drawn as arrows with their time (insights-charts.js).
export function cycleTop(cycles) {
  var all = 60, core = 60;
  cycles.forEach(function (c) {
    if (!c || !c.n) return;
    all = Math.max(all, c.max || 0);
    var fence = spreadForm(c) === "box" ? Math.min(c.max, c.q3 + 1.5 * (c.q3 - c.q1)) : c.median;
    core = Math.max(core, fence || 0);
  });
  return all <= core * 1.5 ? all : core;
}

// "median 29m (24m–41m middle half, 9m–2h 26m all, n=53)".
export function spreadText(c) {
  if (!c || !c.n) return "no done tasks";
  if (c.n === 1) return dur(c.median) + " (1 task)";
  var t = "median " + dur(c.median);
  if (c.q1 !== null && c.q1 !== undefined) t += ", middle half " + durShort(c.q1) + "–" + durShort(c.q3);
  return t + ", range " + durShort(c.min) + "–" + durShort(c.max) + " (n=" + c.n + ")";
}

// ------------------------------------------------------------ findings

function qualified(sprints, get) {
  return sprints.filter(function (s) { var v = get(s); return v && v.n >= CHART_MIN; });
}

export function cycleFinding(sprints) {
  var q = qualified(sprints, function (s) { return s.cycle; });
  if (!q.length) return "Too few done tasks with a cycle time to compare sprints (fewer than " + CHART_MIN + " in each).";
  if (q.length === 1) return "Only " + q[0].name + " has " + CHART_MIN + " or more timed tasks: median " + durShort(q[0].cycle.median) + " (n=" + q[0].cycle.n + ").";
  var a = q[0], z = q[q.length - 1], d = z.cycle.median - a.cycle.median;
  var verb = Math.abs(d) < 0.1 * Math.max(a.cycle.median, 1) ? "held steady" : d > 0 ? "rose" : "fell";
  return "Median cycle time " + verb + ": " + durShort(a.cycle.median) + " in " + a.name + ", " + durShort(z.cycle.median) +
    " in " + z.name + " (" + q.length + " sprints with " + CHART_MIN + "+ timed tasks).";
}

export function throughputFinding(sprints) {
  var total = sprints.reduce(function (n, s) { return n + s.done; }, 0);
  if (!total) return "No tasks were done in these sprints.";
  var best = sprints.reduce(function (b, s) { return s.done > b.done ? s : b; }, sprints[0]);
  var p0 = sprints.reduce(function (n, s) { return n + s.done_by_priority.P0; }, 0);
  return total + " tasks done in " + sprints.length + " sprint" + (sprints.length === 1 ? "" : "s") +
    "; the most in " + best.name + " (" + best.done + ")" + (p0 ? ", " + p0 + " of them P0." : ", none of them P0.");
}

export function firstPassFinding(sprints, totals) {
  var fp = totals.first_pass;
  if (!fp.n) return "No done task had a worker run in these sprints.";
  var t = "First-pass rate " + pct(fp.rate) + " (" + fp.ok + " of " + fp.n + " done tasks with a run)";
  var q = sprints.filter(function (s) { return s.first_pass.n >= CHART_MIN; });
  if (q.length >= 2) {
    var low = q.reduce(function (b, s) { return s.first_pass.rate < b.first_pass.rate ? s : b; }, q[0]);
    if (low.first_pass.rate < fp.rate) t += "; lowest in " + low.name + " at " + pct(low.first_pass.rate) + " (" + low.first_pass.ok + " of " + low.first_pass.n + ")";
  }
  return t + ".";
}

export function modelFinding(models) {
  var m = models.filter(function (x) { return x.finished; });
  if (!m.length) return "No finished worker runs.";
  var lead = m.map(function (x) {
    var bad = [];
    if (x.failed) bad.push(x.failed + " failed");
    if (x.abandoned) bad.push(x.abandoned + " abandoned");
    return x.model + ": " + x.ok + " of " + x.finished + " runs ok (" + pct(x.success_rate) + ")" + (bad.length ? ", " + bad.join(", ") : "");
  });
  return (m.length === 1 ? "Only one model ran: " : "") + lead.slice(0, 3).join("; ") + ".";
}

export var PHASES = [["queue", "Waiting in backlog"], ["in_progress", "In progress"],
                     ["review", "In review"], ["blocked", "Blocked"]];

export function slowFinding(slowest) {
  var t = slowest[0];
  if (!t) return "No timed tasks.";
  var text = "The slowest, " + t.slug + ", took " + durShort(t.cycle_seconds) + " from start to done";
  if (t.phases) {
    var all = PHASES.reduce(function (n, p) { return n + (t.phases[p[0]] || 0); }, 0);
    var big = PHASES.reduce(function (b, p) { return (t.phases[p[0]] || 0) > (t.phases[b[0]] || 0) ? p : b; }, PHASES[1]);
    if (all) text += "; " + pct(t.phases[big[0]] / all) + " of its time was " + big[1].toLowerCase();
  }
  return text + ".";
}

// The groups pmtool/insights.py makes for tasks without one (NO_GROUP): never
// named as the kind of task with the most rework. "(supervisor)" is a real
// squad and stays.
var NO_GROUP = ["(no label)", "(none)", "(no run)"];

export function groupFinding(groups, by) {
  var big = groups.filter(function (g) { return g.done >= CHART_MIN && g.rework_rate !== null; });
  var q = big.filter(function (g) { return NO_GROUP.indexOf(g.key) < 0; });
  if (!q.length && big.length) return "Only tasks without a " + by + " have " + CHART_MIN + " or more done tasks.";
  if (!q.length) return "No " + by + " has " + CHART_MIN + " or more done tasks.";
  var worst = q.reduce(function (b, g) { return g.rework_rate > b.rework_rate ? g : b; }, q[0]);
  if (!worst.rework_rate) return "No rework in any " + by + " with " + CHART_MIN + "+ done tasks.";
  return "Most rework: " + worst.key + ", " + pct(worst.rework_rate) + " (" + worst.rework_tasks + " of " + worst.done + " done tasks).";
}

export function qaFinding(sprints, totals) {
  var qa = totals.qa;
  if (!qa.filed) return "No QA bugs (tasks labelled qa and bug) in these sprints.";
  var withBugs = sprints.filter(function (s) { return s.qa.filed; }).length;
  var t = qa.filed + " QA bug" + (qa.filed === 1 ? "" : "s") + " in " + withBugs + " sprint" + (withBugs === 1 ? "" : "s") + ", " + qa.fixed + " fixed";
  if (qa.fix.n) t += "; median time to fix " + durShort(qa.fix.median) + " (n=" + qa.fix.n + ")";
  return t + ".";
}

export function squadFinding(squads) {
  if (!squads.length) return "No squad session stopped in these sprints, so no cost is recorded.";
  var total = squads.reduce(function (n, s) { return n + s.cost_usd; }, 0);
  return usd(total) + " across " + squads.length + " squad" + (squads.length === 1 ? "" : "s") + "; the most: " + squads[0].squad + " (" + usd(squads[0].cost_usd) + ").";
}
