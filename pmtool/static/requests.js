// PM local board: the Requests panel. A "Requests" button in the header
// (its count: requests waiting on your answer, failed, or finished since
// you last looked) opens a small panel listing this project's requests to
// the PM (Ask the PM, ask.js), newest first, each with its live status;
// a row reopens it in the Ask box. The list is GET /api/requests, fetched
// at start, on request_* events, after the Ask box changes something, and
// every few seconds while an assistant is running (each read lets the
// server notice a finished run). When a run finishes while its request
// isn't open, the change is announced.
import { $, ALL, ago, api, el, enc, eventKind, feature, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { registerCommand } from "/cmdk.js";
import { headerIcon } from "/header-icons.js";
import { requestMessageKind, requestUpdateText } from "/feed-rows.js";

var RUNNING_MS = 2500;
var btn, count, panel, list, rows = [], phases = {}, heard = {}, fresh = {}, timer = null, seq = 0, loadedFor = null;
var asking = null; // the project the list on its way is for (null: none on its way)
// The requests past the newest 50 that the server leaves out of the list
// (GET /api/requests's `older`): their count still counts on the button.
var older = { count: 0, need_you: 0 };

function key(r) { return r.project + "/" + r.id; }

// After the PM's reply: "The PM replied after 6 min"; while the request
// waits on the PM, its wait lines say so instead (request-wait.js, through
// ui hooks so the feed's node tests load this file alone).
function heardText(r) {
  if (r.pm_heard !== "replied") return "";
  return ui.requestReplyText ? ui.requestReplyText(r) : "The PM replied";
}

function build() {
  btn = el("button", "toggle requests-toggle");
  btn.type = "button";
  btn.id = "requests-toggle";
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "requests-panel");
  btn.hidden = true;
  btn.title = "Requests to the PM";
  btn.append(headerIcon("requests"));
  btn.append(el("span", "requests-label", "Requests"));
  count = el("span", "count");
  count.hidden = true;
  btn.append(count);
  btn.addEventListener("click", function () { toggle(); });
  $("activity-toggle").before(btn);

  panel = el("section", "requests-panel");
  panel.id = "requests-panel";
  panel.setAttribute("aria-labelledby", "requests-title");
  panel.hidden = true;
  var head = el("div", "requests-head"), h = el("h2", null, "Requests");
  h.id = "requests-title";
  var ask = el("button", "primary", "Ask the PM");
  ask.type = "button";
  ask.setAttribute("aria-keyshortcuts", "c");
  ask.addEventListener("click", function () { toggle(false); ui.openAsk({ from: btn }); });
  var x = el("button", "icon", "×");
  x.type = "button";
  x.setAttribute("aria-label", "Close requests");
  x.addEventListener("click", function () { toggle(false); refocus(); });
  head.append(h, ask, x);
  list = el("ol", "requests-list");
  panel.append(head, list);
  document.querySelector("header.top").append(panel);
  panel.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); toggle(false); refocus(); }
  });
  document.addEventListener("click", function (e) {
    if (!panel.hidden && !panel.contains(e.target) && !btn.contains(e.target)) toggle(false);
  });
}

// Back to the button, or to the Simple view button while Simple view hides
// it (simple-view.js's anchorFor(btn), through ui: no import cycle).
function anchor(b) { return ui.anchorFor ? ui.anchorFor(b) : b; }
function refocus() { var to = anchor(btn); if (to) to.focus(); }

function toggle(open) {
  open = open === undefined ? panel.hidden : open;
  panel.hidden = !open;
  btn.setAttribute("aria-expanded", String(open));
  if (open) {
    fresh = {};
    paint();
    load();
    var first = list.querySelector("button");
    (first || panel.querySelector(".requests-head .primary")).focus();
  }
}

// ------------------------------------------------------------ loading

function projects() {
  if (state.project !== ALL) return [state.project];
  return state.projects.map(function (p) { return p.name; });
}

export function load() {
  if (timer) clearTimeout(timer);
  timer = null;
  if (!state.ready || !state.projects.length) return;
  var my = ++seq, names = projects(), asked = state.project;
  asking = asked;
  Promise.all(names.map(function (p) {
    return api("GET", "/api/requests?project=" + enc(p)).then(function (d) {
      return { rows: (d.requests || []).map(function (r) { r.project = p; return r; }),
               older: d.older || { count: 0, need_you: 0 } };
    }, function () { return { rows: [], older: { count: 0, need_you: 0 } }; });
  })).then(function (got) {
    if (my !== seq) return;
    asking = null;
    // Asked for another project (switched while it was on its way, e.g. by
    // the poll's rename follow, which doesn't render): ask for this one.
    if (asked !== state.project) { load(); return; }
    loadedFor = asked;
    older = { count: 0, need_you: 0 };
    got.forEach(function (g) { older.count += g.older.count; older.need_you += g.older.need_you; });
    var lists = got.map(function (g) { return g.rows; });
    var next = [].concat.apply([], lists).sort(function (a, b) {
      return String(b.created).localeCompare(String(a.created)) || b.id - a.id;
    });
    notice(next);
    rows = next;
    paint();
    if (rows.some(function (r) { return r.phase === "running"; })) timer = setTimeout(load, RUNNING_MS);
  });
}

// A run that ended while its request wasn't open: say so, and count it.
function notice(next) {
  var showing = ui.askShowing ? ui.askShowing() : null;
  next.forEach(function (r) {
    var k = key(r), was = phases[k], heardWas = heard[k];
    phases[k] = r.phase;
    heard[k] = r.pm_heard;
    // The one change to the wait lines that is announced: the PM replied.
    if (heardWas === "waiting" && r.pm_heard === "replied") announce("Request " + r.id + ": " + heardText(r));
    if (was !== "running" || r.phase === "running") return;
    if (showing && showing.project === r.project && showing.id === r.id) return;
    if (panel.hidden) fresh[k] = true;
    announce("Request " + r.id + ": " + r.label);
  });
}

function attention(r) {
  return r.phase === "waiting" || r.phase === "failed" || !!fresh[key(r)];
}

function paint() {
  paintButton();
  if (!panel.hidden) paintList();
}

function paintButton() {
  btn.hidden = !state.ready || !state.projects.length;
  var n = rows.filter(attention).length + older.need_you, working = rows.some(function (r) { return r.phase === "running"; });
  count.hidden = !n;
  count.textContent = n ? String(n) : "";
  btn.classList.toggle("is-working", working);
  btn.setAttribute("aria-label", "Requests" + (n ? ", " + needYou(n) : "") + (working ? ", assistant working" : ""));
  // On a phone the header has no room: the Ask the PM button carries the
  // count; so does the header's Ask the PM button in Simple view, which
  // hides this one (simple-ask.js).
  paintAsk($("new-task-fab"), n);
  var head = $("ask-head");
  if (head && head.hidden !== btn.hidden) head.hidden = btn.hidden;
  paintAsk(head, n);
}

function paintAsk(b, n) {
  if (!b) return;
  var c = b.querySelector(".count");
  if (!c) { c = el("span", "count"); b.append(c); }
  c.hidden = !n;
  c.textContent = n ? String(n) : "";
  b.setAttribute("aria-label", "Ask the PM" + (n ? ", " + needYou(n, "request") : ""));
}

// "1 needs you", "3 need you"; with a noun, "1 request needs you",
// "3 requests need you".
export function needYou(n, noun) {
  return n + (noun ? " " + noun + (n === 1 ? "" : "s") : "") + (n === 1 ? " needs you" : " need you");
}

function paintList() {
  var had = document.activeElement && list.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  list.replaceChildren();
  if (!rows.length) {
    var li = el("li", "requests-empty");
    li.append("Nothing asked yet. Press ", el("kbd", null, "C"), " to ask the PM for something in your own words.");
    list.append(li);
    return;
  }
  rows.forEach(function (r) {
    var b = el("button", "req-row"), li = el("li");
    b.type = "button";
    b.dataset.key = key(r);
    b.dataset.tone = r.phase;
    // Facts side by side (.meta-line): number, project, age, cost, reply.
    var meta = metaLine(["#" + r.id, state.project === ALL ? r.project : "", ago(r.created),
                         r.cost_usd ? "$" + Number(r.cost_usd).toFixed(2) : "", heardText(r)]);
    b.append(el("span", "req-state", r.label), el("span", "req-body", r.body), meta);
    var wait = ui.requestWaitLines ? ui.requestWaitLines(r, true) : null;
    if (wait) b.append(wait);
    if (attention(r)) b.classList.add("needs");
    b.addEventListener("click", function () {
      delete fresh[key(r)];
      toggle(false);
      ui.openAsk({ project: r.project, id: r.id, from: btn });
    });
    li.append(b);
    // A goal request: the sprint it was planned into, with a link to it
    // (request-goal.js; a hook, so the feed's node tests load this alone).
    var plan = ui.goalPlanLine ? ui.goalPlanLine(r, function () { toggle(false); }) : null;
    if (plan) li.append(plan);
    list.append(li);
  });
  if (older.count) {
    list.append(el("li", "requests-empty requests-older", older.count + " older request" + (older.count === 1 ? "" : "s") +
      " not listed" + (older.need_you ? " (" + older.need_you + " need" + (older.need_you === 1 ? "s" : "") + " you)" : "") +
      ". pm request list shows them all."));
  }
  if (had) {
    var again = list.querySelector('[data-key="' + had + '"]');
    if (again) again.focus({ preventScroll: true });
  }
}

// A request row's facts as a .meta-line of spans (the empty ones left out),
// read aloud apart: a hidden ", " between two (as meta-line.js does; not
// imported here, so the feed's node tests load this file alone).
export function metaLine(bits) {
  var m = el("span", "req-meta meta-line");
  bits.filter(Boolean).forEach(function (t, i) {
    if (i) m.append(el("span", "sr-only meta-sep", ", "));
    m.append(el("span", null, t));
  });
  return m;
}

export function requestRows() { return rows; }

// ------------------------------------------------------------ hooks

// Activity feed sentences (the generic ones say "Request 3 updated").
// feed-rows.js decides which of these events get a feed row at all.
var SAID = { questions: "The PM assistant asked you about request ", result: "The PM assistant finished request ",
             failed: "The PM assistant failed on request ", answers: "You answered the questions on request ",
             undo: "You undid the tasks of request ", withdraw: "You withdrew the goal of request " };
eventKind("request_update", { sentence: function (d) {
  if (requestUpdateText(d)) return requestUpdateText(d);
  return [(d.changes && d.changes.reply ? "The PM replied to request " : "Assistant run updated on request ") + d.request];
} });
eventKind("request_message", { sentence: function (d) {
  var k = requestMessageKind(d);
  if (SAID[k]) return [SAID[k] + d.request];
  if (d.via === "close") return ["The PM closed request " + d.request]; // pm request close's note
  return [(d.author === "pm" ? "The PM replied to request " : "New message on request ") + d.request];
} });

function onEvents(events) {
  if (events.some(function (e) { return /^request_/.test(e.kind); })) load();
}

// Not again while that project's list is on its way: each render before
// it came asked for it again (twice on a first load under load).
function render() {
  if (state.ready && loadedFor !== state.project && asking !== state.project) load();
  else paintButton();
}

// Opened after the event that ran it: a click on the menu's row would
// otherwise reach the panel's click-outside handler and close it at once.
registerCommand({ id: "requests", title: "Show requests to the PM", group: "Go to",
  keywords: "ask assistant inbox", when: function () { return state.ready && state.projects.length > 0; },
  run: function () { setTimeout(showRequests, 0); } });

// The command: the panel, where its button (or the one standing in for it)
// shows; else (a phone, whose header has no Requests button) the Ask the
// PM box, whose list under the compose box is the phone's place for them,
// with focus on the newest request.
function showRequests() {
  if (anchor(btn) || !ui.openAsk) { toggle(true); return; }
  var fab = $("new-task-fab");
  ui.openAsk({ from: fab && fab.getClientRects().length ? fab : undefined });
  var first = document.querySelector("#ask .ask-recent .req-row");
  if (first) first.focus();
}

feature({ name: "requests", order: 201, bind: build, onEvents: onEvents, render: render,
          ui: { refreshRequests: load, requestRows: requestRows } });
