// PM local board: the Insights page's panels, built from GET /api/insights
// (pmtool/insights.py) with insights-charts.js. Each panel answers one
// question the person directing the agents asks:
//   Cycle time        is work getting faster or slower? (median, middle half, range)
//   Tasks done        how much lands per sprint, and how urgent was it?
//   First-pass rate   how often does a worker's first run get it right?
//   Runs by model     which model's runs end ok, fail or are abandoned?
//   Where time went   for the slowest tasks: waiting, working, review, blocked?
//   Breakdown         which kinds of task (label, priority, model, squad,
//                     template) are slow or reworked?
//   QA                bugs QA filed per sprint, time to fix; flaky tests seen
//   Squad cost        what each squad's lead sessions cost (as of their stops)
// n is shown everywhere; fewer than CHART_MIN values are numbers, not marks.
import { el } from "/core.js";
import { CHART_MIN, PHASES, cycleFinding, dur, durShort, firstPassFinding, groupFinding, modelFinding, pct,
         qaFinding, slowFinding, spreadText, squadFinding, throughputFinding, usd } from "/insights-geom.js";
import { PRI, barsFigure, countFigure, cycleFigure, legend, numbers, panel, rateFigure, throughputFigure } from "/insights-charts.js";

// "1 task", "2 tasks": every count with its noun says one in the singular.
export function count(n, one) { return n + " " + (n === 1 ? one : one + "s"); }

export var GROUPS = [["label", "Label"], ["priority", "Priority"], ["template", "Template"], ["model", "Model"], ["squad", "Squad"]];
var OUTCOME_KINDS = { ok: ["ok", null], failed: ["failed", "hatch"], abandoned: ["abandoned", "dots"] };
var PHASE_KINDS = { queue: ["queue", "dots"], in_progress: ["progress", null], review: ["review", "hatch"], blocked: ["blocked", "cross"] };

function fewSprints(sprints) { return sprints.length < CHART_MIN; }

function sprintNumbers(sprints, fmt) {
  return numbers(sprints.map(function (s) { return [s.name, fmt(s)]; }));
}

function cyclePanel(d) {
  var s = d.sprints;
  return panel({
    id: "cycle", title: "Cycle time per sprint", finding: cycleFinding(s),
    figure: fewSprints(s) ? null : cycleFigure(s),
    numbers: sprintNumbers(s, function (x) { return spreadText(x.cycle); }),
    note: "First move to in progress to the last move to done, done tasks only. Box: middle half (from 4 tasks); line: median; whiskers: fastest and slowest; dots: each task when there are fewer than 4. A task far slower than the rest is an arrow at the top with its time, so it doesn't squash the boxes.",
    table: { caption: "Cycle time per sprint", head: ["Sprint", "n", "Median", "Middle half", "Fastest", "Slowest"],
             rows: s.map(function (x) {
               var c = x.cycle;
               return [x.name, c.n, dur(c.median), c.q1 === null ? "–" : durShort(c.q1) + "–" + durShort(c.q3), dur(c.min), dur(c.max)];
             }) }
  });
}

function throughputPanel(d) {
  var s = d.sprints;
  var p = panel({
    id: "done", title: "Tasks done per sprint", finding: throughputFinding(s),
    figure: fewSprints(s) ? null : throughputFigure(s),
    numbers: sprintNumbers(s, function (x) { return x.done + " done"; }),
    table: { caption: "Tasks done per sprint, by priority", head: ["Sprint", "Done", "P0", "P1", "P2", "Of tasks", "Length"],
             rows: s.map(function (x) {
               return [x.name, x.done, x.done_by_priority.P0, x.done_by_priority.P1, x.done_by_priority.P2, x.tasks, dur(x.span_seconds)];
             }) }
  });
  if (!fewSprints(s)) {
    p.querySelector(".ins-figure").after(legend(PRI.map(function (x) { return { label: x[0], cls: x[1], pattern: x[2] }; })));
  }
  return p;
}

function firstPassPanel(d) {
  var s = d.sprints;
  return panel({
    id: "first-pass", title: "First-pass rate per sprint", finding: firstPassFinding(s, d.totals),
    figure: fewSprints(s) ? null : rateFigure(s, function (x) { return x.first_pass; }, "first pass"),
    numbers: sprintNumbers(s, function (x) { return pct(x.first_pass.rate) + " (" + x.first_pass.ok + " of " + x.first_pass.n + ")"; }),
    note: "Done tasks finished by their first worker run, of done tasks that had a run. A sprint with fewer than " + CHART_MIN + " gets no point.",
    table: { caption: "First pass and rework per sprint", head: ["Sprint", "With a run", "First pass", "Rate", "Reworked tasks", "Extra runs"],
             rows: s.map(function (x) {
               return [x.name, x.first_pass.n, x.first_pass.ok, pct(x.first_pass.rate), x.rework_tasks, x.rework_runs];
             }) }
  });
}

function outcomeRows(models) {
  return models.map(function (m) {
    return { label: m.model, total: m.finished,
             parts: [{ key: "ok", value: m.ok }, { key: "failed", value: m.failed }, { key: "abandoned", value: m.abandoned }],
             text: m.model + ": " + count(m.finished, "finished run") + ", " + m.ok + " ok, " + m.failed + " failed, " + m.abandoned + " abandoned" +
                   (m.open ? ", " + m.open + " still open" : "") };
  });
}

function modelPanel(d) {
  var m = d.models.filter(function (x) { return x.runs; });
  var chart = m.filter(function (x) { return x.finished >= CHART_MIN; });
  var p = panel({
    id: "models", title: "Runs by model", finding: modelFinding(m),
    figure: chart.length ? barsFigure(outcomeRows(chart), OUTCOME_KINDS, function (v) { return count(v, "run"); }) : null,
    numbers: m.length ? numbers(m.map(function (x) { return [x.model, x.ok + " ok of " + x.finished + " finished"]; })) : null,
    note: m.length > chart.length ? "Models with fewer than " + CHART_MIN + " finished runs are only in the table." : "Each run counts under the model it was started with.",
    table: { caption: "Run outcomes by model", head: ["Model", "Runs", "Finished", "Ok", "Failed", "Abandoned", "Ok rate"],
             rows: m.map(function (x) { return [x.model, x.runs, x.finished, x.ok, x.failed, x.abandoned, pct(x.success_rate)]; }) }
  });
  if (chart.length) p.querySelector(".ins-figure").after(legend([{ label: "Ok", cls: "ok" }, { label: "Failed", cls: "failed", pattern: "hatch" },
                                                                 { label: "Abandoned", cls: "abandoned", pattern: "dots" }]));
  return p;
}

function slowPanel(d) {
  var t = d.slowest.filter(function (x) { return x.phases; });
  var rows = t.map(function (x) {
    var parts = PHASES.map(function (p) { return { key: p[0], value: x.phases[p[0]] || 0 }; });
    var total = parts.reduce(function (n, p) { return n + p.value; }, 0);
    return { label: x.slug, total: total, parts: parts,
             text: x.slug + " (" + (x.sprint || "no sprint") + "): " + durShort(x.cycle_seconds) + " cycle; " +
                   PHASES.map(function (p) { return p[1].toLowerCase() + " " + durShort(x.phases[p[0]] || 0); }).join(", ") };
  });
  var p = panel({
    id: "slowest", title: "Where the time went: slowest tasks", finding: slowFinding(d.slowest),
    figure: rows.length >= CHART_MIN ? barsFigure(rows, PHASE_KINDS, durShort) : null,
    numbers: rows.length ? numbers(rows.map(function (r) { return [r.label, r.text.split(": ").slice(1).join(": ")]; })) : null,
    note: "From the task's creation to its last move to done, by status.",
    table: { caption: "Time by status for the slowest tasks", head: ["Task", "Sprint", "Cycle"].concat(PHASES.map(function (p) { return p[1]; })),
             rows: t.map(function (x) {
               return [x.slug, x.sprint || "–", dur(x.cycle_seconds)].concat(PHASES.map(function (p) { return dur(x.phases[p[0]] || 0); }));
             }) }
  });
  if (rows.length >= CHART_MIN) {
    p.querySelector(".ins-figure").after(legend(PHASES.map(function (ph) {
      var k = PHASE_KINDS[ph[0]];
      return { label: ph[1], cls: k[0], pattern: k[1] };
    })));
  }
  return p;
}

// The breakdown is a table with an inline bar for the median cycle time and
// one for the rework rate; groups with fewer than CHART_MIN done tasks get
// their numbers but no bars.
function breakdownTable(groups, by) {
  var top = Math.max.apply(null, groups.map(function (g) { return g.cycle.median || 0; }).concat([1]));
  var tb = el("table", "ins-table ins-breakdown");
  tb.append(el("caption", "sr-only", "Breakdown by " + by));
  var tr = el("tr");
  [by[0].toUpperCase() + by.slice(1), "Done", "Median cycle", "Rework", "First pass"].forEach(function (h, i) {
    var th = el("th", i ? "num" : null, h);
    th.scope = "col";
    tr.append(th);
  });
  var head = el("thead");
  head.append(tr);
  var body = el("tbody");
  groups.forEach(function (g) {
    var row = el("tr"), th = el("th", null, g.key), chart = g.done >= CHART_MIN;
    th.scope = "row";
    row.append(th, el("td", "num", g.done + " of " + g.tasks));
    row.append(barCell(dur(g.cycle.median), chart && g.cycle.n >= CHART_MIN ? (g.cycle.median || 0) / top : null, "cycle"));
    row.append(barCell(pct(g.rework_rate) + " (" + g.rework_tasks + ")", chart ? g.rework_rate || 0 : null, "rework"));
    row.append(el("td", "num", pct(g.first_pass.rate) + " (" + g.first_pass.ok + "/" + g.first_pass.n + ")"));
    body.append(row);
  });
  tb.append(head, body);
  return tb;
}

function barCell(text, share, cls) {
  var td = el("td", "num ins-barcell");
  if (share !== null) {
    var bar = el("span", "ins-bar " + cls);
    bar.setAttribute("aria-hidden", "true");
    bar.style.width = Math.max(share > 0 ? 2 : 0, Math.round(share * 100)) + "%";
    var track = el("span", "ins-track");
    track.setAttribute("aria-hidden", "true");
    track.append(bar);
    td.append(track);
  }
  td.append(el("span", null, text));
  return td;
}

function breakdownPanel(d, by, onBy) {
  var groups = d.groups[by] || [];
  var sec = panel({ id: "breakdown", title: "Breakdown", finding: groupFinding(groups, by),
                    note: (by === "label" ? "A task counts under each of its labels. " : by === "model" ? "By the model of each task's first run. " :
                           by === "template" ? "The template whose labels the task carries. " : "") +
                          "Bars only for groups with " + CHART_MIN + "+ done tasks; rework is more than one worker run." });
  var bar = el("div", "segmented ins-by");
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Break down by");
  GROUPS.forEach(function (g) {
    var b = el("button", null, g[1]);
    b.type = "button";
    b.dataset.by = g[0];
    b.setAttribute("aria-pressed", String(g[0] === by));
    b.addEventListener("click", function () { onBy(g[0]); });
    bar.append(b);
  });
  sec.querySelector(".ins-finding").before(bar);
  var fig = sec.querySelector(".ins-figure");
  fig.hidden = false;
  fig.classList.add("ins-scroll");
  if (groups.length) fig.append(breakdownTable(groups, by));
  else fig.append(el("p", "muted", "No tasks."));
  return sec;
}

function qaPanel(d) {
  var s = d.sprints, f = d.flaky;
  var p = panel({
    id: "qa", title: "QA bugs and flaky tests", finding: qaFinding(s, d.totals),
    figure: fewSprints(s) || !d.totals.qa.filed ? null : countFigure(s, function (x) { return x.qa.filed; }, function (x) {
      return count(x.qa.filed, "QA bug") + ", " + x.qa.fixed + " fixed" + (x.qa.fix.n ? ", median time to fix " + durShort(x.qa.fix.median) : "");
    }),
    numbers: null,
    note: "QA bugs: tasks labelled qa and bug, in the sprint they were scheduled in; time to fix runs from filing to done.",
    table: { caption: "QA bugs per sprint", head: ["Sprint", "Filed", "Fixed", "Median time to fix", "Fastest", "Slowest"],
             rows: s.filter(function (x) { return x.qa.filed; }).map(function (x) {
               return [x.name, x.qa.filed, x.qa.fixed, dur(x.qa.fix.median), dur(x.qa.fix.min), dur(x.qa.fix.max)];
             }) }
  });
  var flaky = el("div", "ins-flaky");
  flaky.append(el("h4", null, "Flaky tests seen: " + f.length));
  if (f.length) {
    var ul = el("ul");
    f.forEach(function (x) { ul.append(el("li", null, x.title.replace(/^Flaky test:\s*/i, "") + " (" + x.status + ")")); });
    flaky.append(ul);
  } else {
    flaky.append(el("p", "muted", "No triage item labelled flaky in these sprints."));
  }
  p.append(flaky);
  return p;
}

function squadPanel(d) {
  var q = d.squads;
  var rows = q.map(function (x) {
    return { label: x.squad, total: x.cost_usd, parts: [{ key: "cost", value: x.cost_usd }],
             text: x.squad + ": " + usd(x.cost_usd) + " over " + count(x.sessions, "session") + ", " + count(x.stops, "stop") };
  });
  return panel({
    id: "squads", title: "Squad cost", finding: squadFinding(q),
    figure: rows.length >= CHART_MIN ? barsFigure(rows, { cost: ["neutral", null] }, usd) : null,
    numbers: rows.length && rows.length < CHART_MIN ? numbers(rows.map(function (r) { return [r.label, r.text.split(": ")[1]]; })) : null,
    note: "Recorded when a lead session stops (pm squad ps shows a running one); the supervisor's own cost is not recorded.",
    table: { caption: "Squad cost", head: ["Squad", "Cost", "Sessions", "Stops"],
             rows: q.map(function (x) { return [x.squad, usd(x.cost_usd), x.sessions, x.stops]; }) }
  });
}

export function kpis(d) {
  var t = d.totals, dl = el("dl", "ins-kpis");
  [["Done", String(t.done), "of " + count(t.tasks, "task") + (t.duplicates ? ", " + count(t.duplicates, "duplicate") + " left out" : "")],
   ["Median cycle time", dur(t.cycle.median), "n=" + t.cycle.n + (t.cycle.n > 1 ? ", " + durShort(t.cycle.min) + "–" + durShort(t.cycle.max) : "")],
   ["First-pass rate", pct(t.first_pass.rate), t.first_pass.ok + " of " + count(t.first_pass.n, "task") + " with a run"],
   ["Runs ok", pct(t.runs.finished ? t.runs.ok / t.runs.finished : null), t.runs.ok + " of " + count(t.runs.finished, "finished run")]
  ].forEach(function (k) {
    var box = el("div", "ins-kpi");
    box.append(el("dt", null, k[0]), el("dd", "ins-kpi-value", k[1]), el("dd", "ins-kpi-sub", k[2]));
    dl.append(box);
  });
  return dl;
}

// Every panel for the payload; the breakdown panel's control calls onBy.
export function panels(d, by, onBy) {
  return [cyclePanel(d), throughputPanel(d), firstPassPanel(d), modelPanel(d), slowPanel(d),
          breakdownPanel(d, by, onBy), qaPanel(d), squadPanel(d)];
}

export { breakdownPanel };
