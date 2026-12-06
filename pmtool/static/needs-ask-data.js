// PM local board: the data behind Needs you as questions
// (pmtool/needs_ask.py, docs/needs-you.md). GET /api/needs gives every
// item waiting on you as a question with choices (a task's review, block
// or hand-over, a question the PM or a lead asked with `pm task ask`, a
// squad lead's round, the assistant's questions on a request), the answers
// you sent with whether their reader has read them, and the tasks you kept.
// The board asks only for the questions of the rows the strip shows
// (`rows=`: needs.js names them, its first 3 rows) plus `waiting`, every
// waiting task's id and `updated`, for the counts: 12 KB instead of 125 KB
// on a 300-task board. The other rows' questions come when the list is
// opened, or about to be ("Show all" pointed at or focused: loadFull). It is fetched when the
// project changes and after a poll whose events can change it (NEEDS_KINDS);
// needs.js draws it. Also the Activity feed's sentences for the four event
// kinds the answers log.
import { ALL, api, enc, eventKind, feature, state } from "/core.js";
import { setDrafts } from "/needs-images-data.js";

export var data = { project: undefined, items: [], answered: [], kept: [], byTask: {}, waiting: {},
                    full: false, loaded: false };
var subs = [], loading = null, again = false, timer = null;
var rowsOf = function () { return null; }; // stripRows(): the task ids to ask for, null for all
var allOnce = false;                       // loadFull(): the next load asks for every row's

export function onNeedsData(fn) { subs.push(fn); }
function changed() { subs.forEach(function (fn) { fn(data); }); }

// needs.js: fn(all) gives the ids of the task rows the strip shows, or
// (all true) of every row it lists.
export function stripRows(fn) { rowsOf = fn; }

function store(d, project) {
  var byTask = {}, waiting = {};
  (d.items || []).forEach(function (i) {
    if (i.task) { byTask[i.task.id] = i; waiting[i.task.id] = i.task.updated; }
  });
  // A brief read keeps the questions we have for tasks that didn't change
  // since: a filter that shows other rows then needs no request for them.
  if (d.brief && data.project === project) {
    Object.keys(data.byTask).forEach(function (id) {
      var i = data.byTask[id];
      if (!byTask[id] && d.waiting && d.waiting[id] === i.task.updated) byTask[id] = i;
    });
  }
  data.project = project;
  data.items = d.items || [];
  data.answered = d.answered || [];
  data.kept = d.kept || [];
  data.byTask = byTask;
  data.waiting = d.brief ? d.waiting || {} : waiting;
  data.full = !d.brief;
  data.loaded = true;
  changed();
}

function want() { return state.project === ALL ? "" : state.project || null; }

export function load() {
  var p = want();
  if (p === null || !state.ready) return Promise.resolve(data);
  if (loading) { again = true; return loading; }
  var rows = rowsOf(allOnce), q = [];
  allOnce = false;
  if (p) q.push("project=" + enc(p));
  if (rows) q.push("rows=" + rows.map(enc).join(","));
  var path = "/api/needs" + (q.length ? "?" + q.join("&") : "");
  loading = api("GET", path).then(function (d) { store(d, p); }, function () { /* a blip: keep what we had */ })
    .then(function () {
      loading = null;
      if (again) { again = false; load(); }
      return data;
    });
  return loading;
}

// Soon, once: a burst of events (or renders) makes one request.
export function reload(ms) {
  if (timer) return;
  timer = setTimeout(function () { timer = null; load(); }, ms === undefined ? 120 : ms);
}

// Every row's question, now: the list is about to open. Nothing when we
// have them all (a task the server doesn't list as waiting has none).
export function loadFull() {
  var rows = rowsOf(true);
  if (rows && data.loaded && data.project === want() && rows.every(function (id) {
    var i = data.byTask[id];
    return !(id in data.waiting) || (i && i.task.updated === data.waiting[id]);
  })) return;
  allOnce = true;
  if (timer) { clearTimeout(timer); timer = null; }
  load();
}

// Fresh for this project and these tasks? A task whose `updated` moved
// since the last fetch has a question we haven't seen yet; the tasks in
// `rows` (all of them when it is null) need their question itself.
export function freshFor(tasks, rows) {
  if (!data.loaded || data.project !== want()) return false;
  var kept = {}, need = {};
  data.kept.forEach(function (id) { kept[id] = true; });
  (rows || []).forEach(function (t) { need[t.id] = true; });
  return tasks.every(function (t) {
    if (kept[t.id]) return true;
    if (data.waiting[t.id] !== t.updated) return false;
    var i = data.byTask[t.id];
    return (rows && !need[t.id]) || !!(i && i.task.updated === t.updated);
  });
}

function projectOf(item) { return item.project || state.project; }

// An answer or undo sends back the needs list: only the strip's rows
// (`rows`, as load() asks for them; none when every project is shown, as
// that view loads again), not every row's question (125 KB).
function withRows(body) {
  var rows = want() === "" ? [] : rowsOf(false);
  if (rows) body.rows = rows;
  return body;
}

// `images`: the ids of the item's drafts to send with it (needs-images.js).
export function sendAnswer(item, answers, confirm, images) {
  var body = withRows({ key: item.key, answers: answers, confirm: !!confirm });
  if (images && images.length) body.images = images;
  if (item.kind === "skill") body.seen = { ask_id: item.ask_id };
  if (item.task) body.seen = { ask_id: item.ask_id, updated: item.task.updated };
  return api("POST", "/api/needs/" + enc(projectOf(item)) + "/answer", body).then(function (d) {
    if (want() === "" || want() === projectOf(item)) {
      if (want() === "") load(); else store(d.needs, want());
    }
    return d.answer;
  });
}

export function undoAnswer(receipt) {
  return api("POST", "/api/needs/" + enc(projectOf(receipt)) + "/undo", withRows({ key: receipt.key })).then(function (d) {
    // The answer's images are the reopened question's drafts again.
    if (d.images && d.images.length) setDrafts(projectOf(receipt), receipt.key, d.images);
    if (want() === "") load(); else store(d.needs, want());
    return d;
  });
}

// ------------------------------------------------------------ feed

function asked(d) {
  var q = (d.questions && d.questions[0] && d.questions[0].question) || "";
  var who = d.by === "lead" ? "The lead of squad " + d.squad : "The PM";
  return [who + " asked you" + (q ? ": " + q : "")];
}
eventKind("task_ask", { task: true, sentence: function (d, T) { return asked(d).concat([" (", T, ")"]); } });
eventKind("task_answer", { task: true, sentence: function (d, T) {
  var n = (d.images || []).length;
  return ["You answered on ", T, ": " + (d.words || ((d.choice || "") + (d.text ? ": " + d.text : ""))) +
          (n ? " (" + n + (n === 1 ? " image)" : " images)") : "")];
} });
eventKind("task_answer_undo", { task: true, sentence: function (d, T) { return ["You took back your answer on ", T]; } });
eventKind("task_answer_read", { task: true, sentence: function (d, T) { return ["The PM read your answer on ", T]; } });

// The event kinds that can change what waits on you: a task added, moved,
// edited (a blocked task's note is its question) or deleted; asked,
// answered, an answer taken back or read; a review or a merge; a finished
// run (a new commit asks "Merge this?" again); a request's events (the
// assistant's questions); a squad's (a lead's round, the thread's answers,
// its type and grants: setup); a renamed project. Not comments, run
// heartbeats and starts, the Inbox, views, prefs, the kb or the rest.
export var NEEDS_KINDS = /^(task_(add|delete|ask|answer|answer_undo|answer_read)|status|update|review|merge|merge_batch|run_finish|request_[a-z_]+|squad(_[a-z_]+)?|project_rename|skill_run_(question|answer|end)|skill_source_change)$/;

function onEvents(events) {
  if (events.some(function (e) { return NEEDS_KINDS.test(e.kind || ""); })) reload();
}

var seenProject;
function render() {
  if (!state.ready) return;
  if (want() !== seenProject) { seenProject = want(); reload(0); }
}

function bind() {
  // Returning from the terminal also rechecks secret presence.
  window.addEventListener("focus", function () {
    if (data.items.some(function (item) { return item.kind === "setup" && item.source; })) reload();
  });
}

feature({ name: "needs-ask-data", order: 155, bind: bind, onEvents: onEvents, render: render });
