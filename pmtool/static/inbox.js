// PM local board: the Inbox's data and its ways in. Only what matters, in
// sections computed by the server from the event log (GET /api/inbox, the
// same as `pm inbox`): Waiting on you (tasks for your review, blocked or
// sent to you, the assistant's questions, a paused auto-push), Failures and
// QA bugs (until they are resolved), Results (one roll-up per sprint of
// merged tasks, QA reports, answers to your requests), then one summary
// line counting everything else. Read and snooze state is stored there
// too, so every browser agrees. This module:
//   - registers the page /inbox (pageRoute; inbox-view.js draws it);
//   - adds an Inbox button to the header, next to Requests (icon + count
//     when the header is crowded), whose count is what waits on you: zero,
//     and no count, is the normal state;
//   - puts that count in the tab title: "(2) SkillPM";
//   - G then I opens the Inbox; command-menu entries;
//   - loads the counts at start and again after each poll that brought
//     events (debounced), without a board refetch; under "All projects" it
//     merges every project's inbox. The items themselves (up to LIMIT, 130 KB
//     on a 300-task board) only while the Inbox shows, or when the header
//     button is pointed at or focused: elsewhere a load asks for one item
//     and keeps the counts (data.full false, data.ready false).
// Writes are optimistic: the row changes at once, then the server's answer
// (and the inbox_* event other browsers see) settles it.
import { $, ALL, api, el, enc, errorText, feature, go, routeUrl, showNotice, state, ui } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { headerIcon } from "/header-icons.js";
import { announce } from "/keys.js";
import { goKey } from "/go-keys.js";

pageRoute("inbox", "/inbox");

var RELOAD_MS = 300, LIMIT = 200;
var data = { items: [], snoozedItems: [], summaries: [], unread: 0, waiting: 0, snoozed: 0,
             readable: 0, loadedFor: null, ready: false, full: false, error: null };
var listeners = [], seq = 0, timer = null, btn = null, count = null;
var fullSeq = -1; // the seq of the load that asks for the items
var wantSnoozed = false;

export function inboxData() { return data; }
export function onInboxChange(fn) { listeners.push(fn); }
export function itemId(i) { return i.project + " " + i.key; }
export function canReadAll() { return data.full ? data.items.some(readable) : data.readable > 0; }

function projects() {
  if (state.project !== ALL) return [state.project];
  return state.projects.map(function (p) { return p.name; });
}

function fetchAll(names, extra, limit) {
  return Promise.all(names.map(function (p) {
    return api("GET", "/api/inbox?project=" + enc(p) + "&limit=" + (limit || LIMIT) + extra).then(function (d) {
      (d.items || []).forEach(function (i) { i.project = p; });
      return d;
    });
  }));
}

function newest(a, b) {
  return String(b.time).localeCompare(String(a.time)) || b.event_id - a.event_id;
}

function sum(lists, k) { return lists.reduce(function (n, d) { return n + (d[k] || 0); }, 0); }

// Reload every project's counts, and its items (and the snoozed ones while
// they show) when the Inbox shows or `items` asks for them.
export function loadInbox(items) {
  if (timer) { clearTimeout(timer); timer = null; }
  if (!state.ready || !state.projects.length) return Promise.resolve();
  var my = ++seq, names = projects(), forProject = state.project;
  var all = !!items || state.view === "inbox";
  fullSeq = all ? my : -1;
  return Promise.all([fetchAll(names, "", all ? LIMIT : 1),
                      all && wantSnoozed ? fetchAll(names, "&snoozed=1") : Promise.resolve(null)])
    .then(function (res) {
      if (my !== seq) return;
      var lists = res[0];
      data.items = all ? [].concat.apply([], lists.map(function (d) { return d.items || []; })).sort(newest) : [];
      data.unread = sum(lists, "unread");
      data.waiting = sum(lists, "waiting");
      data.readable = sum(lists, "readable");
      data.summaries = lists.map(function (d, k) { return Object.assign({ project: names[k] }, d.summary || {}); });
      data.snoozed = sum(lists, "snoozed");
      data.snoozedItems = res[1] ? [].concat.apply([], res[1].map(function (d) { return d.items || []; })).sort(newest) : [];
      data.loadedFor = forProject;
      data.ready = data.full = all;
      data.error = null;
      changed();
    }, function (err) {
      if (my !== seq) return;
      data.error = err.message;
      data.ready = true;
      changed();
    });
}

// The items, unless they are in or on their way (the header button's
// pointer and focus: the page then opens with them).
function warm() {
  if (state.ready && state.projects.length && !data.full && fullSeq !== seq) loadInbox(true);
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
  data.waiting = data.items.filter(function (i) { return i.section === "waiting"; }).length;
}

// What "Mark all read" reads: everything but what waits on you.
function readable(i) { return i.unread && i.section !== "waiting"; }

function changed() {
  paintButton();
  paintTitle();
  listeners.forEach(function (fn) { fn(); });
}

function post(path, body) {
  return api("POST", path, body).catch(function (err) {
    showNotice(errorText("Couldn't update the inbox: ", err));
    throw err;
  }).then(function (r) { scheduleLoad(); return r; }, function () { scheduleLoad(); });
}

// ------------------------------------------------------------ writes

export function setRead(item, read) {
  if (item.unread === !read) return Promise.resolve();
  item.unread = !read;
  item.new_count = 0;
  (item.members || []).forEach(function (m) { m.unread = !read; });
  recount();
  changed();
  return post("/api/inbox/read", { project: item.project, key: item.key, read: read });
}

export function readAll() {
  if (!data.full) return loadInbox(true).then(function () { if (data.full) return readAll(); });
  var names = {};
  data.items.forEach(function (i) {
    if (readable(i)) { names[i.project] = true; i.unread = false; i.new_count = 0; }
  });
  var list = Object.keys(names);
  if (!list.length) { announce("Nothing to mark read"); return Promise.resolve(); }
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

function build() {
  btn = el("button", "toggle inbox-open");
  btn.type = "button";
  btn.id = "inbox-open";
  btn.title = "Inbox (G then I)";
  btn.hidden = true;
  btn.append(headerIcon("inbox"), el("span", "inbox-label", "Inbox"));
  count = el("span", "count");
  count.hidden = true;
  btn.append(count);
  btn.addEventListener("click", function () { openInbox(); });
  btn.addEventListener("pointerenter", warm);
  btn.addEventListener("focus", warm);
  var before = $("requests-toggle") || $("activity-toggle");
  before.before(btn);
}

function paintButton() {
  if (!btn) return;
  btn.hidden = !state.ready || !state.projects.length;
  var n = data.waiting;
  count.hidden = !n;
  count.textContent = n ? String(n) : "";
  btn.setAttribute("aria-label", "Inbox" + (n ? ", " + n + " waiting on you" : ""));
  var cur = state.view === "inbox" ? "page" : "false";
  if (btn.getAttribute("aria-current") !== cur) btn.setAttribute("aria-current", cur);
}

// "(2) SkillPM" (what waits on you): after every render (renderOrder 990, so after the views
// set their own title) and whenever the count changes.
function paintTitle() {
  var base = document.title.replace(/^\(\d+\) /, "");
  var want = (data.waiting ? "(" + data.waiting + ") " : "") + base;
  if (document.title !== want) document.title = want;
}

export function openInbox() {
  if (state.view === "inbox") { if (ui.focusInbox) ui.focusInbox(); return; }
  go(routeUrl("inbox"));
}

// G then I (go-keys.js has the rule every G key follows).
goKey("i", "Inbox", openInbox);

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
    data.summaries = [];
    data.unread = data.waiting = data.snoozed = data.readable = 0;
    data.full = false;
    loadInbox();
  } else if (state.view === "inbox" && !data.full && !timer && fullSeq !== seq) {
    loadInbox(); // opened: its items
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
  when: canReadAll,
  run: function () { readAll(); } });

feature({ name: "inbox", order: 310, renderOrder: 990, bind: build, onEvents: onEvents, render: render,
          ui: { loadInbox: loadInbox } });
