// PM local board: the data behind Needs you as questions
// (pmtool/needs_ask.py, docs/needs-you.md). GET /api/needs gives every
// item waiting on you as a question with choices (a task's review, block
// or hand-over, a question the PM or a lead asked with `pm task ask`, a
// squad lead's round, the assistant's questions on a request), the answers
// you sent with whether their reader has read them, and the tasks you kept.
// It is fetched when the project changes and after each poll's events;
// needs.js draws it. Also the Activity feed's sentences for the four
// event kinds the answers log.
import { ALL, api, enc, eventKind, feature, state } from "/core.js";

export var data = { project: undefined, items: [], answered: [], kept: [], byTask: {}, loaded: false };
var subs = [], loading = null, again = false, timer = null;

export function onNeedsData(fn) { subs.push(fn); }
function changed() { subs.forEach(function (fn) { fn(data); }); }

function store(d, project) {
  var byTask = {};
  (d.items || []).forEach(function (i) { if (i.task) byTask[i.task.id] = i; });
  data.project = project;
  data.items = d.items || [];
  data.answered = d.answered || [];
  data.kept = d.kept || [];
  data.byTask = byTask;
  data.loaded = true;
  changed();
}

function want() { return state.project === ALL ? "" : state.project || null; }

export function load() {
  var p = want();
  if (p === null || !state.ready) return Promise.resolve(data);
  if (loading) { again = true; return loading; }
  var path = "/api/needs" + (p ? "?project=" + enc(p) : "");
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

// Fresh for this project and these tasks? (A task whose `updated` moved
// since the last fetch has a question we haven't seen yet.)
export function freshFor(tasks) {
  if (!data.loaded || data.project !== want()) return false;
  var kept = {};
  data.kept.forEach(function (id) { kept[id] = true; });
  return tasks.every(function (t) {
    var i = data.byTask[t.id];
    return kept[t.id] || (i && i.task.updated === t.updated);
  });
}

function projectOf(item) { return item.project || state.project; }

export function sendAnswer(item, answers, confirm) {
  var body = { key: item.key, answers: answers, confirm: !!confirm };
  if (item.task) body.seen = { ask_id: item.ask_id, updated: item.task.updated };
  return api("POST", "/api/needs/" + enc(projectOf(item)) + "/answer", body).then(function (d) {
    if (want() === "" || want() === projectOf(item)) {
      if (want() === "") load(); else store(d.needs, want());
    }
    return d.answer;
  });
}

export function undoAnswer(receipt) {
  return api("POST", "/api/needs/" + enc(projectOf(receipt)) + "/undo", { key: receipt.key }).then(function (d) {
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
  return ["You answered on ", T, ": " + (d.words || ((d.choice || "") + (d.text ? ": " + d.text : "")))];
} });
eventKind("task_answer_undo", { task: true, sentence: function (d, T) { return ["You took back your answer on ", T]; } });
eventKind("task_answer_read", { task: true, sentence: function (d, T) { return ["The PM read your answer on ", T]; } });

// Every poll's events may change what waits on you (a task moved, a lead
// asked, the assistant asked, the PM read an answer).
function onEvents(events) { if (events.length) reload(); }

var seenProject;
function render() {
  if (!state.ready) return;
  if (want() !== seenProject) { seenProject = want(); reload(0); }
}

feature({ name: "needs-ask-data", order: 155, onEvents: onEvents, render: render });
