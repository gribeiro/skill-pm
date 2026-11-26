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

var RUNNING_MS = 2500;
var btn, count, panel, list, rows = [], phases = {}, fresh = {}, timer = null, seq = 0, loadedFor = null;

function key(r) { return r.project + "/" + r.id; }

function build() {
  btn = el("button", "toggle requests-toggle");
  btn.type = "button";
  btn.id = "requests-toggle";
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "requests-panel");
  btn.hidden = true;
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"]].forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  path.setAttribute("d", "M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z");
  svg.append(path);
  btn.append(svg);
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
  x.addEventListener("click", function () { toggle(false); btn.focus(); });
  head.append(h, ask, x);
  list = el("ol", "requests-list");
  panel.append(head, list);
  document.querySelector("header.top").append(panel);
  panel.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); toggle(false); btn.focus(); }
  });
  document.addEventListener("click", function (e) {
    if (!panel.hidden && !panel.contains(e.target) && !btn.contains(e.target)) toggle(false);
  });
}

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
  var my = ++seq, names = projects();
  Promise.all(names.map(function (p) {
    return api("GET", "/api/requests?project=" + enc(p)).then(function (d) {
      return (d.requests || []).map(function (r) { r.project = p; return r; });
    }, function () { return []; });
  })).then(function (lists) {
    if (my !== seq) return;
    loadedFor = state.project;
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
    var k = key(r), was = phases[k];
    phases[k] = r.phase;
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
  var n = rows.filter(attention).length, working = rows.some(function (r) { return r.phase === "running"; });
  count.hidden = !n;
  count.textContent = n ? String(n) : "";
  btn.classList.toggle("is-working", working);
  btn.setAttribute("aria-label", "Requests" + (n ? ", " + n + " need you" : "") + (working ? ", assistant working" : ""));
  // On a phone the header has no room: the Ask the PM button carries the count.
  var fab = $("new-task-fab");
  if (!fab) return;
  var c = fab.querySelector(".count");
  if (!c) { c = el("span", "count"); fab.append(c); }
  c.hidden = !n;
  c.textContent = n ? String(n) : "";
  fab.setAttribute("aria-label", "Ask the PM" + (n ? ", " + n + " request" + (n === 1 ? "" : "s") + " need you" : ""));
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
    var meta = "#" + r.id + (state.project === ALL ? " · " + r.project : "") + " · " + ago(r.created) +
               (r.cost_usd ? " · $" + Number(r.cost_usd).toFixed(2) : "");
    b.append(el("span", "req-state", r.label), el("span", "req-body", r.body), el("span", "req-meta", meta));
    if (attention(r)) b.classList.add("needs");
    b.addEventListener("click", function () {
      delete fresh[key(r)];
      toggle(false);
      ui.openAsk({ project: r.project, id: r.id, from: btn });
    });
    li.append(b);
    list.append(li);
  });
  if (had) {
    var again = list.querySelector('[data-key="' + had + '"]');
    if (again) again.focus({ preventScroll: true });
  }
}

export function requestRows() { return rows; }

// ------------------------------------------------------------ hooks

// Activity feed sentences (the generic ones say "Request 3 updated").
var STATUS_TEXT = { working: "the PM assistant is on it", "new": "waiting on the PM",
                    planned: "tasks filed", answered: "answered", declined: "closed" };
eventKind("request_update", { sentence: function (d) {
  var c = d.changes || {};
  if (c.status) return ["Request " + d.request + ": " + (STATUS_TEXT[c.status["new"]] || c.status["new"])];
  if (c.reply) return ["The PM replied to request " + d.request];
  return ["Request " + d.request + ": assistant run updated"];
} });
eventKind("request_message", { sentence: function (d) {
  var p = String(d.preview || ""), k = (p.match(/"kind": "(\w+)"/) || [])[1];
  var text = { questions: "The PM assistant asked you about request ", result: "The PM assistant finished request ",
               failed: "The PM assistant failed on request ", answers: "You answered the questions on request ",
               undo: "You undid the tasks of request " }[k];
  if (text) return [text + d.request];
  return [(d.author === "pm" ? "The PM replied on request " : "New message on request ") + d.request];
} });


function onEvents(events) {
  if (events.some(function (e) { return /^request_/.test(e.kind); })) load();
}

function render() {
  if (state.ready && loadedFor !== state.project) load();
  else paintButton();
}

registerCommand({ id: "requests", title: "Show requests to the PM", group: "Go to",
  keywords: "ask assistant inbox", when: function () { return state.ready && state.projects.length > 0; },
  run: function () { toggle(true); } });

feature({ name: "requests", order: 201, bind: build, onEvents: onEvents, render: render,
          ui: { refreshRequests: load, requestRows: requestRows } });
