// PM local board: worker runs on cards and in the detail sheet.
// /api/stats (per project, for the board's sprint scope) gives each task's
// run count, rework, whether a run is open and outcome counts. It doesn't say
// when the open run started or which outcome came last, so for the tasks
// that need it (an open run, or any failed run) this module also reads their
// runs from /api/runs/<project>?slugs=..., one request per CHUNK tasks whose
// counts changed (routes/task_runs.py), cached until the counts change.
// It imports only core.js; board.js and detail.js call the render helpers.
import { ALL, SPRINT_PREFIX, api, el, enc, feature, state, ui, when } from "/core.js";
import { routeChip, routeKey } from "/card-route.js";

var STATS_MS = 30000;
var CHUNK = 200;   // slugs per /api/runs request (task_runs.MAX_SLUGS)
var KINDS = /^(run_start|run_finish|status|sprint_.*)$/;
var stats = {};    // "project/slug" -> a stats.task_stats row
var payloads = {}; // project -> the whole /api/stats payload (sprint.js)
var details = {};  // "project/slug" -> {sig, runs} from the task endpoint
var scope = null;  // scopeKey() the map was built for
var fetchedAt = 0;
var inflight = null, again = false, asking = null; // asking: the scope inflight is for
var sheet = null;  // {runs} shown in the open detail sheet

function key(project, slug) { return project + "/" + slug; }

function sprintParam() {
  if (state.project !== ALL && state.sprint.indexOf(SPRINT_PREFIX) === 0) {
    return state.sprint.slice(SPRINT_PREFIX.length);
  }
  return "all";
}

function scopeKey() { return state.gen + "|" + state.project + "|" + sprintParam(); }

// Same "counts" signature for a stats row and for a runs list.
function sigOf(runs, finished) { return runs + ":" + finished; }
function listSig(list) {
  return sigOf(list.length, list.filter(function (r) { return r.finished; }).length);
}

// ------------------------------------------------------------ fetching

// Called from board render(): fetch when the project or sprint scope moved,
// unless that scope is already being asked for (each render while the first
// /api/stats was on its way asked for it again: 2 on every first load).
export function syncRuns() {
  var sk = scopeKey();
  if (state.projects.length && sk !== scope && !(inflight && asking === sk)) loadRuns();
}

// core.js hook: the events of one poll, before the board refetches.
export function onEvents(events) {
  if (events.some(function (e) { return KINDS.test(e.kind || ""); })) loadRuns();
}

// Right after a project switch, state.sprint still names the old project's
// sprint until refresh() has the new project's sprint list (and the sprint
// picker its default); asking then would 404. refresh() sets squadsFor.
function scopeReady() {
  return state.project === ALL || state.squadsFor === state.project;
}

function loadRuns() {
  if (!scopeReady()) return Promise.resolve();
  if (inflight) { again = true; return inflight; }
  var sk = scopeKey(), sprint = sprintParam();
  asking = sk;
  var projects = state.project !== ALL ? [state.project]
    : state.projects.map(function (p) { return p.name; });
  inflight = Promise.all(projects.map(function (p) {
    return api("GET", "/api/stats?project=" + enc(p) + "&sprint=" + enc(sprint))
      .then(function (d) { return { p: p, tasks: (d && d.tasks) || [], data: d }; }, function (err) {
        if (err.status === 404) return { p: p, tasks: [], data: null };
        throw err;
      });
  })).then(function (res) {
    var next = {}, nextPayloads = {};
    res.forEach(function (r) {
      nextPayloads[r.p] = r.data;
      r.tasks.forEach(function (t) { next[key(r.p, t.slug)] = Object.assign({ project: r.p }, t); });
    });
    return fillDetails(next).then(function () {
      if (sk !== scopeKey()) return;
      stats = next;
      payloads = nextPayloads;
      scope = sk;
      fetchedAt = Date.now();
      ui.render();
    });
  }).catch(function () { /* keep the old map; the next tick retries */ })
    .then(function () {
      inflight = null;
      if (again || (sk !== scopeKey() && state.projects.length)) { again = false; loadRuns(); }
    });
  return inflight;
}

function fillDetails(rows) {
  var want = {}; // project -> slugs whose counts changed
  Object.keys(rows).forEach(function (k) {
    var s = rows[k];
    if (!s.open_run && !(s.outcomes && s.outcomes.failed)) return;
    if (details[k] && details[k].sig === sigOf(s.runs, s.finished_runs)) return;
    (want[s.project] = want[s.project] || []).push(s.slug);
  });
  var asks = [];
  Object.keys(want).forEach(function (p) {
    for (var i = 0; i < want[p].length; i += CHUNK) asks.push([p, want[p].slice(i, i + CHUNK)]);
  });
  return Promise.all(asks.map(function (a) {
    return api("GET", "/api/runs/" + enc(a[0]) + "?slugs=" + a[1].map(enc).join(",")).then(function (d) {
      var got = (d && d.runs) || {};
      a[1].forEach(function (slug) {
        var list = got[slug];
        if (list) details[key(a[0], slug)] = { sig: listSig(list), runs: list };
      });
    }, function () { /* no detail: the chips show without the elapsed time */ });
  }));
}

// The /api/stats payload for `project` in the board's current sprint scope
// (totals, sprints, ...), or null until it has been fetched for that scope.
export function statsPayload(project) {
  return scope === scopeKey() ? payloads[project] || null : null;
}

// ------------------------------------------------------------ formatting

// Same style as stats.fmt_duration: 45s, 3m 20s, 2h 14m, 1d 3h.
export function duration(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  var s = Math.max(0, Math.floor(seconds));
  if (s < 60) return s + "s";
  var m = Math.floor(s / 60);
  s %= 60;
  if (m < 60) return s ? m + "m " + s + "s" : m + "m";
  var h = Math.floor(m / 60);
  m %= 60;
  if (h < 24) return h + "h " + m + "m";
  return Math.floor(h / 24) + "d " + (h % 24) + "h";
}

// Coarse time since `iso` for chips: <1m, 12m, 2h 5m, 1d 3h.
export function elapsed(iso) {
  var t = Date.parse(iso);
  if (!t) return "";
  var secs = (Date.now() - t) / 1000;
  if (secs < 60) return "<1m";
  return duration(Math.floor(secs / 60) * 60);
}

// ------------------------------------------------------------ cards

// {open, run, started, rework, lastFailed} for a task, or null.
function info(t) {
  var k = key(t.project, t.slug);
  var s = stats[k];
  if (!s) return null;
  var d = details[k] && details[k].sig === sigOf(s.runs, s.finished_runs) ? details[k].runs : null;
  var open = null, lastFailed = false;
  if (d) {
    var finished = d.filter(function (r) { return r.finished; });
    open = d.filter(function (r) { return !r.finished; }).pop() || null;
    lastFailed = !!finished.length && finished[finished.length - 1].outcome === "failed";
  } else {
    // Without the list, only "every finished run failed" is certain.
    lastFailed = !!s.finished_runs && s.outcomes && s.outcomes.failed === s.finished_runs;
  }
  return {
    open: !!s.open_run,
    run: open ? open.run : s.runs, // a task has one open run: the latest start
    started: open ? open.started : null,
    rework: s.rework || 0,
    lastFailed: lastFailed
  };
}

// What the chips and the card's description show, minus the elapsed time
// (board.js's card key: a running chip's "12m" moves in place, tickRuns()).
// The route chip's key (card-route.js) comes last, so [0] stays "running".
export function runKey(t) {
  var i = info(t), r = routeKey(t);
  if (!i) return r ? [null, null, null, null, null, r] : null;
  return [i.open, i.run, i.started, i.rework, i.lastFailed, r];
}

// An elapsed-time label ("12m") that tickRuns() keeps current; `chip`
// for the run chip's own words (sinceWords).
function since(iso, chip) {
  var s = el("span", chip ? "since on-chip" : "since", sinceWords(iso, chip));
  s.dataset.since = iso;
  return s;
}

// Words for an elapsed time: the card's description says "for under a
// minute", the run chip "just started" (pass-2.md, "Run chip wording");
// tables and the peek keep "<1m".
export function sinceWords(iso, chip) {
  var s = elapsed(iso);
  return s === "<1m" ? (chip ? "just started" : "under a minute") : s;
}

// The chips for a card (maybe none). An open run replaces "last run failed".
// The route chip (card-route.js: where the task will go, when it isn't the
// project's default model) comes after them.
export function runChips(t) {
  var i = info(t) || {};
  var chips = [];
  if (i.open) {
    // One inline box inside the flex chip, so the space before "12m" stays.
    // "Run 1, just started", "Run 1, 2h 5m": one line on a card at 1024 px
    // (pass-2.md, "Run chip wording"); the pulsing dot says it is running,
    // and the title and the card's description say it in words. Each
    // phrase still never breaks (css/812-run-chip-fit.css) for a narrower
    // card or a wider theme font.
    var c = el("span", "run-chip running"), text = el("span");
    text.append(el("span", "run-what", "Run " + i.run + ","));
    if (i.started) {
      text.append(" ", since(i.started, true));
      c.title = "Run " + i.run + " is running; it started " + when(i.started);
    } else {
      text.append(" ", el("span", "since", "running"));
      c.title = "Run " + i.run + " is running";
    }
    c.append(text);
    chips.push(c);
  } else if (i.lastFailed) {
    chips.push(el("span", "run-chip failed", "Last run failed"));
  }
  if (i.rework) chips.push(el("span", "run-chip rework", "Rework " + i.rework));
  var route = routeChip(t);
  if (route) chips.push(route);
  if (!chips.length) return null;
  var row = el("div", "runs");
  row.append.apply(row, chips);
  return row;
}

// The end of the card's description: ", running run 2 for 12m, rework 1"
// (the elapsed time a since() label), or "".
export function runLabel(t) {
  var i = info(t);
  if (!i) return "";
  var out = document.createDocumentFragment(), parts = [];
  if (i.open) {
    out.append(", running run " + i.run);
    if (i.started) out.append(" for ", since(i.started));
  } else if (i.lastFailed) parts.push("last run failed");
  if (i.rework) parts.push("rework " + i.rework);
  if (parts.length) out.append(", " + parts.join(", "));
  return out;
}

// Move every elapsed label ([data-since]: chips, card descriptions) in place.
export function tickRuns(root) {
  (root || document).querySelectorAll("[data-since]").forEach(function (n) {
    var s = n.classList.contains("since") ? sinceWords(n.dataset.since, n.classList.contains("on-chip"))
      : elapsed(n.dataset.since);
    if (n.textContent !== s) n.textContent = s;
  });
}

// ------------------------------------------------------------ detail sheet

// A run's own events: the sheet's Runs table and Transcript section tell
// them, so its event list leaves them out.
export function isRunEvent(ev) { return ev.kind === "run_start" || ev.kind === "run_finish" || ev.kind === "run_transcript"; }

// The task endpoint's `runs` for `t`, fetched by someone else (poll.js):
// cached, so the chips needn't fetch them again.
export function noteRuns(t, runs) {
  if (Array.isArray(runs)) details[key(t.project, t.slug)] = { sig: listSig(runs), runs: runs };
}

// Show `runs` (the task endpoint's list) in the sheet; null hides the section.
export function showRuns(runs, t) {
  sheet = runs && runs.length ? { runs: runs } : null;
  if (sheet && t) details[key(t.project, t.slug)] = { sig: listSig(runs), runs: runs };
  renderRunsTable();
}

function renderRunsTable() {
  var wrap = document.getElementById("detail-runs-wrap");
  var box = document.getElementById("detail-runs");
  if (!wrap || !box) return;
  wrap.hidden = !sheet;
  if (!sheet) { box.replaceChildren(); return; }
  var table = el("table", "runs-table");
  var head = el("tr");
  ["#", "Model", "Started", "Duration", "Outcome", "Verdict"].forEach(function (h) {
    var th = el("th", null, h);
    th.scope = "col";
    head.append(th);
  });
  var thead = el("thead");
  thead.append(head);
  var tbody = el("tbody");
  sheet.runs.slice().reverse().forEach(function (r) {
    var tr = el("tr");
    var open = !r.finished;
    tr.append(el("td", "num", r.run));
    tr.append(modelCell(r));
    var st = el("td");
    var tm = el("time", null, shortWhen(r.started));
    tm.dateTime = r.started || "";
    tm.title = when(r.started);
    st.append(tm);
    tr.append(st);
    tr.append(el("td", "num", open ? elapsed(r.started) : duration(r.seconds)));
    var oc = el("td");
    var chip = el("span", "outcome", open ? "running" : (r.outcome || "—"));
    chip.dataset.outcome = open ? "running" : (r.outcome || "");
    oc.append(chip);
    tr.append(oc);
    var v = el("td", "verdict");
    if (r.verdict) v.append(el("span", null, r.verdict));
    else if (open) v.append(el("span", "muted", "in progress"));
    if (r.note) v.append(el("span", "run-note", "Note: " + r.note));
    tr.append(v);
    tbody.append(tr);
  });
  table.append(thead, tbody);
  box.replaceChildren(table);
}

// Who ran a run: "codex", "claude", "command" (pm worker launch), or the
// PM host's own sub-agent with its host: "sub-agent, Claude Code".
var HOST_NAMES = { "claude-code": "Claude Code", codex: "Codex", antigravity: "Antigravity" };
function runnerWords(r) {
  if (!r.runner) return "";
  if (r.runner !== "subagent") return r.runner;
  return "sub-agent" + (r.host ? ", " + (HOST_NAMES[r.host] || r.host) : "");
}

// The Model cell: "gpt-6.2-sol (codex)", "opus (sub-agent, Claude Code)",
// then "routed to <model>" when routing chose another model, and "ran on
// <model>" when the transcript names another one. Old runs (no runner)
// show their model alone, as before.
function modelCell(r) {
  var td = el("td", "run-model"), how = runnerWords(r);
  td.append(el("span", "run-model-id", r.model || "—"));
  if (how) {
    // "(sub-agent," and "Claude Code)" each stay whole (never "(sub-").
    var who = el("span", "run-runner"), parts = ("(" + how + ")").split(", ");
    parts.forEach(function (w, i) {
      if (i) who.append(" ");
      who.append(el("span", "run-runner-part", w + (i < parts.length - 1 ? "," : "")));
    });
    td.append(" ", who);
  }
  [["routed to ", r.routed_model], ["ran on ", r.model_used]].forEach(function (p) {
    if (!p[1] || p[1] === r.model) return;
    var line = el("span", "run-model-more", p[0]);
    line.append(el("span", "run-model-id", p[1]));
    td.append(line);
  });
  return td;
}

function shortWhen(iso) {
  var t = Date.parse(iso);
  if (!t) return iso || "";
  return new Date(t).toLocaleString([], { month: "short", day: "numeric",
                                          hour: "2-digit", minute: "2-digit" });
}

// ------------------------------------------------------------ timer

// Refetch at least every 30 s while visible, and move the elapsed times on
// the chips (in place) and in the sheet.
export function bindRuns() {
  setInterval(function () {
    if (document.hidden || !state.ready) return;
    if (Date.now() - fetchedAt >= STATS_MS - 1000) loadRuns();
    tickRuns();
    renderRunsTable();
  }, STATS_MS / 2);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && state.ready && Date.now() - fetchedAt >= STATS_MS) loadRuns();
  });
}

// poll.js's single-task refetches carry the task's runs.
feature({ name: "runs", order: 50, bind: bindRuns, onEvents: onEvents,
          taskFetched: function (t, data) { noteRuns(t, data.runs); } });
