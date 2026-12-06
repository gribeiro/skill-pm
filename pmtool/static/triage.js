// PM local board: the Triage page (/triage), a view like Settings. Problems
// workers (or the PM, QA) found outside their task's scope wait here until
// you or the PM accept one (it becomes a backlog task), decline it with a
// reason, mark it a duplicate of a task, or snooze it (pmtool/triage.py).
//   - a compact header link (icon and the count of new items, the same
//     pattern as the Requests button) opens the page; G then T anywhere;
//   - the list shows new items oldest first (source, the task it was found
//     during, which opens that task, suggested priority, age), with filter
//     buttons for Snoozed, Accepted, Declined and Duplicates; the pane on
//     the right shows the selected item (triage-pane.js) and its actions
//     (triage-forms.js);
//   - keys on the page: J/K move, 1 accept, 2 decline, 3 duplicate,
//     H snooze; the command menu has the same actions;
//   - GET /api/triage/<project>?status=all, per project when "All projects"
//     is picked; refetched on triage_* events and when a snooze runs out.
// Rows are kept across polls (syncChildren) and the pane is rebuilt only
// when its item changes and no form is open, so nothing typed is lost.
import { $, ALL, ago, api, el, enc, eventKind, feature, go, state, ui, when } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { headerIcon } from "/header-icons.js";
import { announce, typing } from "/keys.js";
import { goKey } from "/go-keys.js";
import { fillMeta } from "/meta-line.js";
import { syncChildren } from "/reconcile.js";
import { formOpen, startAction, closeForm } from "/triage-forms.js";
import { SOURCE, paintPane, resetPane, statusText, taskLink } from "/triage-pane.js";

var FILTERS = [["new", "New"], ["snoozed", "Snoozed"], ["accepted", "Accepted"],
               ["declined", "Declined"], ["duplicate", "Duplicates"]];
var link, linkCount, view, filterBox, list, pane, empty;
var items = [], nextSprint = {}, filter = "new", selected = null, loadedFor = null;
var seq = 0, wake = null, rowsByKey = {}, loadingFor = null;

export function keyOf(it) { return it.project + "#" + it.id; }
export function itemByKey(k) { return items.filter(function (it) { return keyOf(it) === k; })[0] || null; }
export function nextSprintOf(project) { return nextSprint[project] || null; }
export function isOpen(it) { return !!it && (it.status === "new" || it.status === "snoozed"); }
function onPage() { return state.view === "triage"; }
function url() { return "/triage" + (state.project ? "?project=" + enc(state.project) : ""); }
function newCount() { return items.filter(function (it) { return it.status === "new"; }).length; }

// ------------------------------------------------------------ building

function build() {
  link = el("a", "toggle triage-open");
  link.id = "triage-open";
  link.href = "/triage";
  link.dataset.route = "";
  link.title = "Triage (G then T)";
  link.hidden = true;
  linkCount = el("span", "count");
  linkCount.hidden = true;
  link.append(headerIcon("triage"), el("span", "triage-open-text", "Triage"), linkCount);
  var before = $("requests-toggle") || $("activity-toggle");
  before.before(link);

  view = el("section", "triage-view page");
  view.id = "triage-view";
  view.setAttribute("aria-labelledby", "triage-title");
  view.hidden = true;
  var head = el("div", "triage-head page-head"), h = el("h2", null, "Triage"), titles = el("div", "page-head-titles");
  h.id = "triage-title";
  h.tabIndex = -1;
  titles.append(h, el("p", "page-head-sub", "Problems found outside a task’s scope wait here: accept one to make it a task, or decline, mark as a duplicate or snooze it."));
  head.append(titles);
  filterBox = el("div", "triage-filters");
  filterBox.setAttribute("role", "group");
  filterBox.setAttribute("aria-label", "Show");
  FILTERS.forEach(function (f) {
    var b = el("button", "chip", f[1]);
    b.type = "button";
    b.dataset.filter = f[0];
    b.append(el("span", "triage-n"));
    b.addEventListener("click", function () { setFilter(f[0]); });
    filterBox.append(b);
  });
  var layout = el("div", "triage-layout");
  var col = el("div", "triage-col");
  list = el("ul", "triage-list");
  list.setAttribute("aria-label", "Triage items");
  empty = el("p", "triage-empty muted");
  empty.hidden = true;
  col.append(list, empty);
  pane = el("section", "triage-pane");
  pane.id = "triage-pane";
  pane.setAttribute("aria-label", "Selected item");
  layout.append(col, pane);
  view.append(head, filterBox, layout);
  document.querySelector("main .wrap").append(view);
  list.addEventListener("click", onListClick);
  window.addEventListener("keydown", onKey, true);
  if (/^\/+triage\/?$/.test(window.location.pathname)) document.documentElement.classList.add("view-triage");
}

// ------------------------------------------------------------ loading

function projects() {
  if (state.project !== ALL) return [state.project];
  return state.projects.map(function (p) { return p.name; });
}

export function load() {
  if (!state.ready || !state.projects.length) return Promise.resolve();
  var my = ++seq, names = projects(), forProject = state.project;
  loadingFor = forProject;
  return Promise.all(names.map(function (p) {
    return api("GET", "/api/triage/" + enc(p) + "?status=all").then(function (d) {
      nextSprint[p] = d.next_sprint;
      return (d.items || []).map(function (it) { it.project = p; return it; });
    }, function () { return []; });
  })).then(function (lists) {
    if (my !== seq) return;
    loadingFor = null;
    loadedFor = forProject;
    items = [].concat.apply([], lists);
    armWake();
    paint();
    ui.triageItemsLoaded?.();
  });
}

// A snooze that runs out: fetch again just after (the server decides).
function armWake() {
  if (wake) clearTimeout(wake);
  wake = null;
  var soon = null;
  items.forEach(function (it) {
    var t = it.status === "snoozed" && Date.parse(it.snoozed_until || "");
    if (t && (soon === null || t < soon)) soon = t;
  });
  if (soon !== null) wake = setTimeout(load, Math.min(Math.max(soon - Date.now(), 0) + 1500, 2147483000));
}

// ------------------------------------------------------------ painting

function shown() {
  var out = items.filter(function (it) { return it.status === filter; });
  if (filter === "new") return out.sort(function (a, b) { return String(a.created).localeCompare(String(b.created)) || a.id - b.id; });
  return out.sort(function (a, b) { return String(b.updated).localeCompare(String(a.updated)) || b.id - a.id; });
}

function paint() {
  paintLink();
  if (!view) return;
  var on = onPage();
  document.documentElement.classList.toggle("view-triage", on);
  view.hidden = !on;
  if (!on) return;
  document.title = "Triage · SkillPM";
  var counts = {};
  items.forEach(function (it) { counts[it.status] = (counts[it.status] || 0) + 1; });
  filterBox.querySelectorAll("button").forEach(function (b) {
    var f = b.dataset.filter, n = counts[f] || 0, p = f === filter ? "true" : "false";
    if (b.getAttribute("aria-pressed") !== p) b.setAttribute("aria-pressed", p);
    var s = b.querySelector(".triage-n"), t = n ? " " + n : "";
    if (s.textContent !== t) s.textContent = t;
  });
  var rows = shown();
  if (!selected || !rows.some(function (it) { return keyOf(it) === selected; })) {
    if (!formOpen()) selected = rows.length ? keyOf(rows[0]) : null;
  }
  paintList(rows);
  paintPane(pane, selected ? itemByKey(selected) : null, selected, formOpen());
}

function paintLink() {
  if (!link) return;
  var n = newCount(), cur = onPage() ? "page" : "false";
  link.hidden = !state.ready || !state.projects.length;
  link.href = url();
  if (link.getAttribute("aria-current") !== cur) link.setAttribute("aria-current", cur);
  linkCount.hidden = !n;
  linkCount.textContent = n ? String(n) : "";
  link.classList.toggle("has-new", n > 0);
  link.setAttribute("aria-label", "Triage" + (n ? ", " + n + " new" : ""));
}

function rowSig(it) {
  return [it.status, it.title, it.source, it.from_task, it.from_task_title, it.suggested_priority,
          it.created, it.updated, it.task, it.task_title, keyOf(it) === selected].join("\u0001");
}

function buildRow(it) {
  var li = el("li", "triage-row"), b = el("button", "triage-pick");
  li.dataset.key = keyOf(it);
  b.type = "button";
  b.dataset.key = keyOf(it);
  if (keyOf(it) === selected) b.setAttribute("aria-current", "true");
  var meta = el("span", "triage-meta");
  var age = el("span", "triage-age", ago(it.created));
  age.dataset.ts = it.created;
  fillMeta(meta, [it.suggested_priority ? el("span", "pri " + it.suggested_priority, it.suggested_priority) : null,
                  SOURCE[it.source] || it.source, state.project === ALL ? it.project : null, age]);
  b.append(el("span", "triage-title", it.title), meta, el("span", "sr-only", statusText(it)));
  li.append(b);
  if (it.from_task) li.append(taskLink("Found during ", it.project, it.from_task, it.from_task_title));
  return li;
}

function paintList(rows) {
  var want = rows.map(function (it) {
    var k = keyOf(it), sig = rowSig(it), have = rowsByKey[k];
    if (!have || have.sig !== sig) {
      var hadFocus = have && have.node.contains(document.activeElement);
      var node = buildRow(it);
      if (have) have.node.replaceWith(node);
      have = rowsByKey[k] = { node: node, sig: sig };
      if (hadFocus) node.querySelector(".triage-pick").focus({ preventScroll: true });
    }
    return have.node;
  });
  var keep = {};
  rows.forEach(function (it) { keep[keyOf(it)] = rowsByKey[keyOf(it)]; });
  rowsByKey = keep;
  syncChildren(list, want);
  // One Tab stop: the selected row.
  list.querySelectorAll(".triage-pick").forEach(function (b) { b.tabIndex = b.dataset.key === selected ? 0 : -1; });
  empty.hidden = rows.length > 0;
  var label = (FILTERS.filter(function (f) { return f[0] === filter; })[0] || [0, ""])[1].toLowerCase();
  empty.textContent = loadedFor === null ? "Loading triage…" : filter === "new" ? "Nothing to triage. New findings from workers and the PM show up here." : "No " + label + " items.";
}


// ------------------------------------------------------------ actions

function setFilter(f) {
  if (formOpen()) closeForm(false);
  filter = f;
  selected = null;
  paint();
  var b = list.querySelector(".triage-pick");
  if (b) b.focus({ preventScroll: true });
}

export function select(k, focus) {
  if (formOpen()) closeForm(false);
  selected = k;
  paint();
  if (focus) {
    var b = list.querySelector('.triage-pick[data-key="' + k.replace(/"/g, '\\"') + '"]');
    if (b) { b.focus({ preventScroll: false }); b.scrollIntoView({ block: "nearest" }); }
  }
}

export function openTriageItem(project, id) {
  const item = items.find(it => it.project === project && it.id === id);
  if (!item || loadedFor !== project || !onPage()) return false;
  filter = item.status;
  select(keyOf(item), true);
  if (window.matchMedia("(max-width: 860px)").matches) pane.scrollIntoView({ block: "start" });
  return true;
}

function step(dir) {
  var rows = shown();
  if (!rows.length) return;
  var i = rows.findIndex(function (it) { return keyOf(it) === selected; });
  i = i < 0 ? 0 : Math.min(Math.max(i + dir, 0), rows.length - 1);
  select(keyOf(rows[i]), true);
}

// After a decision: the next new item takes the selection.
export function decided(it, message) {
  announce(message);
  var rows = shown(), i = rows.findIndex(function (x) { return keyOf(x) === keyOf(it); });
  var next = rows[i + 1] || rows[i - 1] || null;
  selected = next ? keyOf(next) : null;
  resetPane();
  return load().then(function () {
    var b = selected && list.querySelector('.triage-pick[tabindex="0"]');
    if (b) b.focus({ preventScroll: true });
    else $("triage-title").focus({ preventScroll: true });
  });
}

function openTask(id, from) {
  if (ui.openDetail) ui.openDetail(id, from);
}

function onListClick(e) {
  var t = e.target.closest ? e.target.closest("button") : null;
  if (!t) return;
  if (t.dataset.task) openTask(t.dataset.task, t);
  else if (t.dataset.key) {
    select(t.dataset.key, true);
    // Stacked layout: the pane is under the list, so bring it into view.
    if (window.matchMedia && window.matchMedia("(max-width: 860px)").matches) pane.scrollIntoView({ block: "start" });
  }
}

function act(name, from) {
  var it = selected ? itemByKey(selected) : null;
  if (!it) { announce("Nothing selected"); return; }
  if (name !== "reopen" && !isOpen(it)) { announce("“" + it.title + "” is already " + it.status); return; }
  startAction(name, it, pane.querySelector(".triage-form-slot"), from || pane.querySelector('[data-action="' + name + '"]'));
}

function bindPane() {
  pane.addEventListener("click", function (e) {
    var t = e.target.closest ? e.target.closest("button") : null;
    if (!t || !pane.contains(t)) return;
    if (t.dataset.task) openTask(t.dataset.task, t);
    else if (t.dataset.action) act(t.dataset.action, t);
  });
}

function dialogOpen() { return !!document.querySelector("dialog[open]"); }

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (typing(e.target) || typing(document.activeElement) || dialogOpen()) return;
  var k = (e.key || "").toLowerCase();
  if (!onPage() || formOpen() || e.shiftKey) return;
  var inList = list.contains(document.activeElement);
  var map = { j: 1, k: -1 };
  if (inList) { map.arrowdown = 1; map.arrowup = -1; }
  var fn = null;
  if (map[k]) fn = function () { step(map[k]); };
  else if (k === "1") fn = function () { act("accept"); };
  else if (k === "2") fn = function () { act("decline"); };
  else if (k === "3") fn = function () { act("duplicate"); };
  else if (k === "h") fn = function () { act("snooze"); };
  if (!fn) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  fn();
}

// G then T (go-keys.js has the rule every G key follows).
goKey("t", "Triage", openTriage);

export function openTriage() {
  if (onPage()) { $("triage-title").focus(); return; }
  go(url());
  setTimeout(function () { var h = $("triage-title"); if (h && onPage()) h.focus({ preventScroll: true }); }, 0);
}

// ------------------------------------------------------------ hooks

function who(d) { return d.by === "you" ? "You" : "The PM"; }
function q(d) { return "“" + (d.title || "an item") + "”"; }
eventKind("triage_add", { board: false, sentence: function (d) {
  return [(SOURCE[d.source] || "Someone") + " sent " + q(d) + " to triage" + (d.from ? " (found during " + d.from + ")" : "")];
} });
eventKind("triage_accept", { task: true, sentence: function (d, T) { return [who(d) + " accepted " + q(d) + " from triage as ", T]; } });
eventKind("triage_duplicate", { task: true, sentence: function (d, T) { return [who(d) + " marked " + q(d) + " in triage as a duplicate of ", T]; } });
eventKind("triage_decline", { board: false, sentence: function (d) { return [who(d) + " declined " + q(d) + " in triage" + (d.reason ? ": " + d.reason : "")]; } });
eventKind("triage_snooze", { board: false, sentence: function (d) {
  var u = String(d.until || "");
  return [who(d) + " snoozed " + q(d) + " in triage until " + (u.indexOf("sprint:") === 0 ? u.slice(7) + " starts" : when(u))];
} });
eventKind("triage_reopen", { board: false, sentence: function (d) { return [who(d) + " reopened " + q(d) + " in triage"]; } });

function onEvents(events) {
  if (events.some(function (e) { return /^triage_/.test(e.kind) || e.kind === "skill_source_undo"; })) load();
}

// Which page shows never waits for the items: until they are in, the page
// is up (empty) and the board is off (squads-list-board-on-top).
// A load already running for this project is left to finish: starting
// one on every render would drop each reply for the next, and with slow
// replies none would land. After a project switch the other project's
// list goes at once (an empty page until the items arrive).
function render() {
  if (!state.ready || loadedFor === state.project) { paint(); return; }
  if (loadedFor !== null && !formOpen()) {
    items = []; selected = null; loadedFor = null;
    paint();
  }
  showPage();
  if (loadingFor !== state.project) load();
}

function showPage() {
  if (!view) return;
  document.documentElement.classList.toggle("view-triage", onPage());
  view.hidden = !onPage();
}

function bind() { build(); bindPane(); }

registerCommand(function () {
  var it = onPage() && selected ? itemByKey(selected) : null, out = [
    { id: "go:triage", title: "Go to Triage", group: "Go to", hint: "G T",
      keywords: "triage inbox findings found problems queue",
      when: function () { return !onPage() && state.ready && state.projects.length > 0; },
      run: openTriage }];
  if (isOpen(it)) {
    [["accept", "Accept"], ["decline", "Decline"], ["duplicate", "Mark as duplicate"], ["snooze", "Snooze"]].forEach(function (a) {
      out.push({ id: "triage:" + a[0], title: "Triage: " + a[1] + " “" + it.title + "”", group: "Triage",
                 keywords: "triage " + a[0], run: function () { act(a[0]); } });
    });
  }
  return out;
});

feature({ name: "triage", order: 320, bind: bind, onEvents: onEvents, render: render,
          ui: { refreshTriage: load } });
