// PM local board: the Inbox's data and its ways in. What happened that
// matters to you since you last looked (merges, tasks sent to you, blocks,
// failed runs, comments from the PM, sprint closes, failed pushes...),
// computed by the server from the event log (GET /api/inbox, the same as
// `pm inbox`); read and snooze state is stored there too, so every browser
// agrees. This module:
//   - registers the page /inbox (pageRoute; inbox-view.js draws it);
//   - adds an Inbox button with the unread count to the header, next to
//     Requests (icon + count when the header is crowded);
//   - puts the unread count in the tab title: "(3) ServicePM";
//   - G then I opens the Inbox; command-menu entries;
//   - loads the items at start and again after each poll that brought
//     events (debounced), without a board refetch; under "All projects" it
//     merges every project's inbox.
// Writes are optimistic: the row changes at once, then the server's answer
// (and the inbox_* event other browsers see) settles it.
import { $, ALL, api, el, enc, feature, go, routeUrl, showNotice, state, ui } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { announce, typing } from "/keys.js";

pageRoute("inbox", "/inbox");

var RELOAD_MS = 300, CHORD_MS = 1500, LIMIT = 200;
var data = { items: [], snoozedItems: [], unread: 0, needsYou: 0, snoozed: 0, loadedFor: null, ready: false, error: null };
var listeners = [], seq = 0, timer = null, btn = null, count = null, chordAt = 0;
var wantSnoozed = false;

export function inboxData() { return data; }
export function onInboxChange(fn) { listeners.push(fn); }
export function itemId(i) { return i.project + " " + i.key; }

function projects() {
  if (state.project !== ALL) return [state.project];
  return state.projects.map(function (p) { return p.name; });
}

function fetchAll(names, extra) {
  return Promise.all(names.map(function (p) {
    return api("GET", "/api/inbox?project=" + enc(p) + "&limit=" + LIMIT + extra).then(function (d) {
      (d.items || []).forEach(function (i) { i.project = p; });
      return d;
    });
  }));
}

function newest(a, b) {
  return String(b.time).localeCompare(String(a.time)) || b.event_id - a.event_id;
}

// Reload every project's items (and the snoozed ones while they show).
export function loadInbox() {
  if (timer) { clearTimeout(timer); timer = null; }
  if (!state.ready || !state.projects.length) return Promise.resolve();
  var my = ++seq, names = projects(), forProject = state.project;
  return Promise.all([fetchAll(names, ""), wantSnoozed ? fetchAll(names, "&snoozed=1") : Promise.resolve(null)])
    .then(function (res) {
      if (my !== seq) return;
      var lists = res[0];
      data.items = [].concat.apply([], lists.map(function (d) { return d.items || []; })).sort(newest);
      data.unread = lists.reduce(function (n, d) { return n + (d.unread || 0); }, 0);
      data.needsYou = lists.reduce(function (n, d) { return n + (d.needs_you || 0); }, 0);
      data.snoozed = lists.reduce(function (n, d) { return n + (d.snoozed || 0); }, 0);
      data.snoozedItems = res[1] ? [].concat.apply([], res[1].map(function (d) { return d.items || []; })).sort(newest) : [];
      data.loadedFor = forProject;
      data.ready = true;
      data.error = null;
      changed();
    }, function (err) {
      if (my !== seq) return;
      data.error = err.message;
      data.ready = true;
      changed();
    });
}

export function showSnoozed(on) {
  wantSnoozed = !!on;
  return loadInbox();
}

function scheduleLoad() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(loadInbox, RELOAD_MS);
}

function recount() {
  data.unread = data.items.filter(function (i) { return i.unread; }).length;
  data.needsYou = data.items.filter(function (i) { return i.unread && i.needs_you; }).length;
}

function changed() {
  paintButton();
  paintTitle();
  listeners.forEach(function (fn) { fn(); });
}

function post(path, body) {
  return api("POST", path, body).catch(function (err) {
    showNotice("Couldn't update the inbox: " + err.message);
    throw err;
  }).then(function (r) { scheduleLoad(); return r; }, function () { scheduleLoad(); });
}

// ------------------------------------------------------------ writes

export function setRead(item, read) {
  if (item.unread === !read) return Promise.resolve();
  item.unread = !read;
  recount();
  changed();
  return post("/api/inbox/read", { project: item.project, key: item.key, read: read });
}

export function readAll() {
  var names = {};
  data.items.forEach(function (i) { if (i.unread) { names[i.project] = true; i.unread = false; } });
  var list = Object.keys(names);
  if (!list.length) { announce("Nothing unread"); return Promise.resolve(); }
  recount();
  changed();
  announce("Marked all read");
  return Promise.all(list.map(function (p) {
    return post("/api/inbox/read", { project: p, all: true, read: true });
  }));
}

// until: {until: "<UTC time>"} or {until_change: true} or {until: null}.
export function snooze(item, until) {
  if (until.until !== null) {
    data.items = data.items.filter(function (i) { return itemId(i) !== itemId(item); });
    recount();
  } else {
    data.snoozedItems = data.snoozedItems.filter(function (i) { return itemId(i) !== itemId(item); });
  }
  changed();
  return post("/api/inbox/snooze", Object.assign({ project: item.project, key: item.key }, until));
}

// Opening the Inbox records "seen" (items stay unread until opened or marked).
export function markSeen() {
  projects().forEach(function (p) {
    api("POST", "/api/inbox/seen", { project: p }).catch(function () { /* not worth a notice */ });
  });
}

// ------------------------------------------------------------ header and title

function icon() {
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"]]
    .forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  path.setAttribute("d", "M2 9.5 3.8 3h8.4L14 9.5V13H2zM2 9.5h3.5l1 1.5h3l1-1.5H14");
  svg.append(path);
  return svg;
}

function build() {
  btn = el("button", "toggle inbox-open");
  btn.type = "button";
  btn.id = "inbox-open";
  btn.title = "Inbox (G then I)";
  btn.hidden = true;
  btn.append(icon(), el("span", "inbox-label", "Inbox"));
  count = el("span", "count");
  count.hidden = true;
  btn.append(count);
  btn.addEventListener("click", function () { openInbox(); });
  var before = $("requests-toggle") || $("activity-toggle");
  before.before(btn);
  window.addEventListener("keydown", onKey, true);
}

function paintButton() {
  if (!btn) return;
  btn.hidden = !state.ready || !state.projects.length;
  var n = data.unread;
  count.hidden = !n;
  count.textContent = n ? String(n) : "";
  btn.setAttribute("aria-label", "Inbox" + (n ? ", " + n + " unread" : ""));
  var cur = state.view === "inbox" ? "page" : "false";
  if (btn.getAttribute("aria-current") !== cur) btn.setAttribute("aria-current", cur);
}

// "(3) ServicePM": after every render (renderOrder 990, so after the views
// set their own title) and whenever the count changes.
function paintTitle() {
  var base = document.title.replace(/^\(\d+\) /, "");
  var want = (data.unread ? "(" + data.unread + ") " : "") + base;
  if (document.title !== want) document.title = want;
}

export function openInbox() {
  if (state.view === "inbox") { if (ui.focusInbox) ui.focusInbox(); return; }
  go(routeUrl("inbox"));
}

function dialogOpen() { return !!document.querySelector("dialog[open]"); }

// G then I (within CHORD_MS), when not typing and no dialog is open.
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (typing(e.target) || typing(document.activeElement) || dialogOpen()) { chordAt = 0; return; }
  var k = (e.key || "").toLowerCase();
  if (k === "g" && !e.shiftKey) { chordAt = Date.now(); return; }
  if (k === "i" && !e.shiftKey && chordAt && Date.now() - chordAt <= CHORD_MS) {
    chordAt = 0;
    e.preventDefault();
    e.stopImmediatePropagation();
    openInbox();
    return;
  }
  if (k !== "shift") chordAt = 0;
}

// ------------------------------------------------------------ hooks

function onEvents(events) {
  if (events.length) scheduleLoad();
}

function render() {
  if (state.ready && state.projects.length && data.loadedFor !== state.project && !timer) {
    data.loadedFor = state.project; // one load per project switch
    data.items = [];
    data.snoozedItems = [];
    data.ready = false;
    data.unread = data.needsYou = data.snoozed = 0;
    loadInbox();
  }
  paintButton();
  paintTitle();
}

registerCommand({ id: "go:inbox", title: "Go to Inbox", group: "Go to", hint: "G I",
  keywords: "inbox notifications updates unread what changed",
  when: function () { return state.ready && state.projects.length > 0 && state.view !== "inbox"; },
  run: function () { openInbox(); } });
registerCommand({ id: "inbox:read-all", title: "Inbox: mark all read", group: "Inbox",
  keywords: "inbox clear read all notifications", hint: "Shift E",
  when: function () { return data.unread > 0; },
  run: function () { readAll(); } });

feature({ name: "inbox", order: 310, renderOrder: 990, bind: build, onEvents: onEvents, render: render,
          ui: { loadInbox: loadInbox } });
