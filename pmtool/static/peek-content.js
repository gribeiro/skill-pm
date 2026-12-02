// PM local board: what the card peek (peek.js) shows, as plain data. No
// imports and no DOM, so a Node test can run it: peekModel() turns a task
// from the board's payload (plus, once fetched, its runs and comments) into
// the fields the popover draws, peekSummary() into one sentence for the
// screen-reader announcement, and peekSig() is what a poll compares so an
// unchanged peek is never redrawn.

// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

export var DETAIL_LINES = 12;  // the detail's first lines, as plain text
var LINE_MAX = 160;            // longer lines are cut with "…"
var COMMENT_MAX = 140;
var AUTHOR = { you: "You", pm: "PM", worker: "Worker" };
var OUTCOME = { ok: "finished", failed: "failed", abandoned: "abandoned" };

function clip(s, n) {
  s = String(s || "");
  return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
}

// The first `max` lines of `text`: runs of blank lines become one, leading
// and trailing blank lines go, each line is cut at LINE_MAX characters.
// {lines, more}: more is true when something was left out.
export function firstLines(text, max) {
  var all = String(text || "").replace(/\r\n?/g, "\n").split("\n");
  var out = [], blank = false, cut = false;
  for (var i = 0; i < all.length; i++) {
    var line = all[i].replace(/\s+$/, "");
    if (!line.trim()) { blank = out.length > 0; continue; }
    if (out.length + (blank ? 1 : 0) >= max) { cut = true; break; }
    if (blank) out.push("");
    blank = false;
    if (line.length > LINE_MAX) cut = true;
    out.push(clip(line, LINE_MAX));
  }
  return { lines: out, more: cut };
}

// Same style as stats.fmt_duration and runs.js's duration(): 45s, 3m 20s,
// 2h 14m, 1d 3h.
export function duration(seconds) {
  if (seconds === null || seconds === undefined || isNaN(seconds)) return "";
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

// Coarse time since an open run started, as runs.js's elapsed() (which
// moves the label in place while the peek shows): <1m, 12m, 2h 5m.
export function since(secs) {
  if (isNaN(secs)) return "";
  return secs < 60 ? "<1m" : duration(Math.floor(secs / 60) * 60);
}

// The latest run of `runs` (runs.list_runs, oldest first): {run, state,
// model, elapsed, verdict, started}; state is "running" while it is open,
// else its outcome in words; started only while open. null when none.
export function latestRun(runs, now) {
  if (!Array.isArray(runs) || !runs.length) return null;
  var r = runs[runs.length - 1], open = !r.finished;
  return {
    run: r.run, open: open, started: open ? String(r.started || "") : "",
    state: open ? "running" : (OUTCOME[r.outcome] || String(r.outcome || "finished")),
    failed: !open && r.outcome === "failed",
    model: r.model || "", verdict: r.verdict || "",
    // A finished run recorded as 0 seconds (finished in the second it
    // started, or no time kept) says nothing rather than "took 0s".
    elapsed: open ? since((now - Date.parse(r.started)) / 1000) : (r.seconds > 0 ? duration(r.seconds) : "")
  };
}

// The newest comment of `comments` (oldest first): {author, line} with its
// first non-empty line, or null.
export function lastComment(comments) {
  if (!Array.isArray(comments) || !comments.length) return null;
  var c = comments[comments.length - 1];
  var line = String(c.body || "").split("\n").map(function (x) { return x.trim(); })
    .filter(Boolean)[0] || "";
  return { author: AUTHOR[c.author] || String(c.author || ""), line: clip(line, COMMENT_MAX) };
}

// t: a task of the board's payload. opts: {tasks (the board's tasks, for
// dependency and parent statuses), statusLabel ({status: "In progress"}),
// extra (the fetched {runs, comments}, or null while it is loading,
// undefined when nothing needs fetching), now (ms), pinned (shown without a
// held key: the hint says how to close it)}.
export function peekModel(t, opts) {
  var o = opts || {}, labels = o.statusLabel || {}, tasks = o.tasks || [];
  var byKey = {};
  tasks.forEach(function (x) { byKey[x.project + "\n" + x.slug] = x; });
  function other(slug) { return byKey[t.project + "\n" + slug] || null; }
  function lane(s) { return labels[s] || s || ""; }
  var parent = t.parent ? other(t.parent) : null;
  var deps = (Array.isArray(t.depends_on) ? t.depends_on : []).map(function (slug) {
    var d = other(slug);
    return { slug: slug, status: d ? d.status : "", statusLabel: d ? lane(d.status) : "not on the board" };
  });
  var extra = o.extra, loading = extra === null;
  return {
    id: t.id, title: t.title || "Untitled task", slug: t.slug || "", project: t.project || "",
    status: t.status || "backlog", statusLabel: lane(t.status || "backlog"),
    priority: t.priority || "", owner: t.owner || "", sprint: sprintText(t.sprint),
    labels: Array.isArray(t.labels) ? t.labels.slice() : [],
    detail: firstLines(t.detail, DETAIL_LINES),
    notes: String(t.notes || "").trim(),
    parent: t.parent ? { slug: t.parent, title: parent ? parent.title : "",
                         statusLabel: parent ? lane(parent.status) : "" } : null,
    progress: t.progress && t.progress.total ? { done: t.progress.done, total: t.progress.total } : null,
    deps: deps,
    loading: loading,
    failed: !!(extra && extra.error),
    run: extra ? latestRun(extra.runs, o.now || Date.now()) : null,
    comment: extra ? lastComment(extra.comments) : null,
    comments: t.comment_count || 0,
    pinned: !!o.pinned
  };
}

// What a poll compares: the model minus a running run's moving elapsed time
// (the popover ticks that label in place).
export function peekSig(m) {
  var run = m.run ? Object.assign({}, m.run, { elapsed: m.run.open ? "" : m.run.elapsed }) : null;
  return JSON.stringify(Object.assign({}, m, { run: run }));
}

function runWords(r) {
  var bits = ["run " + r.run + " " + r.state];
  if (r.model) bits.push(r.model);
  if (r.elapsed) bits.push((r.open ? "for " : "took ") + r.elapsed);
  if (r.verdict) bits.push("verdict " + r.verdict);
  return bits.join(", ");
}
export { runWords };

// A sentence ends with one stop, whatever the text ended with.
function stop(s) { return /[.!?…]$/.test(s) ? s : s + "."; }

// One sentence for the polite announcement when a peek opens.
export function peekSummary(m) {
  var out = [m.title + (m.slug ? " (" + m.slug + ")" : "") + "."];
  var facts = [m.statusLabel];
  if (m.priority) facts.push(m.priority);
  if (m.owner) facts.push("owner " + m.owner);
  if (m.sprint) facts.push("sprint " + m.sprint);
  if (m.labels.length) facts.push("labels " + m.labels.join(", "));
  out.push(facts.join(", ") + ".");
  if (m.parent) out.push("Part of " + (m.parent.title || m.parent.slug) + ".");
  if (m.progress) out.push(m.progress.done + " of " + m.progress.total + " sub-tasks done.");
  if (m.deps.length) {
    out.push("Depends on " + m.deps.map(function (d) { return d.slug + " (" + d.statusLabel + ")"; }).join(", ") + ".");
  }
  if (m.notes) out.push(stop("Notes: " + clip(m.notes.replace(/\s+/g, " "), COMMENT_MAX)));
  if (m.detail.lines.length) out.push(stop("Detail: " + clip(m.detail.lines.filter(Boolean).join(" "), 200)));
  if (m.run) out.push("Latest " + runWords(m.run) + ".");
  if (m.comment) out.push(stop("Last comment by " + m.comment.author + ": " + m.comment.line));
  out.push("Enter opens it.");
  return out.join(" ");
}
