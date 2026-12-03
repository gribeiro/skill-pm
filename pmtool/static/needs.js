// PM local board: why a task needs you, the `pm status` ranking, and the
// "Needs you" strip above the lanes: every row a question with choices,
// answered in place (needs-rows.js, needs-ask.js; data from
// needs-ask-data.js; docs/needs-you.md). The predicate itself is
// needsYou() in state.js (it mirrors db.needs_you).
import { $, ALL, ago, el, isEscalation, needsYou, state, when } from "/core.js";
import { syncChildren } from "/reconcile.js";
import { data, freshFor, loadFull, onNeedsData, reload, stripRows } from "/needs-ask-data.js";
import { askLine, badgeFor, doneLine, fillRow, receiptList } from "/needs-rows.js";
import { focusAfter, focusMark, restoreFocus } from "/needs-focus.js";

// db.NEEDS_YOU_RANK: blocked first, then review, then the rest.
var RANK = { blocked: 0, review: 1, in_progress: 2, backlog: 3 };

// The reason shown on badges: "Blocked", "Review" or "Assigned to you".
export function needsReason(t) {
  if (!needsYou(t)) return "";
  if (t.status === "blocked") return "Blocked";
  if (t.status === "review") return "Review";
  return "Assigned to you";
}

// data-reason value for styling: "blocked", "review" or "you".
export function reasonKey(t) {
  return t.status === "blocked" || t.status === "review" ? t.status : "you";
}

function cmp(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

// Same order as `pm status --all`: (rank, priority, project, slug).
export function byNeedsRank(a, b) {
  var ra = RANK[a.status], rb = RANK[b.status];
  ra = ra === undefined ? 9 : ra;
  rb = rb === undefined ? 9 : rb;
  return (ra - rb) || cmp(String(a.priority || ""), String(b.priority || "")) ||
    cmp(String(a.project || ""), String(b.project || "")) ||
    cmp(String(a.slug || ""), String(b.slug || ""));
}

export function badge(t) {
  var b = el("span", "needs-badge", needsReason(t));
  b.dataset.reason = reasonKey(t);
  return b;
}

// A blocked task with owner pm: not a needs-you badge, it waits on the PM.
export var ESCALATION_TITLE = "Escalation: waiting on the PM";
export function escalationBadge(t) {
  if (!isEscalation(t)) return null;
  var b = el("span", "escalation-badge", "Escalation");
  b.title = ESCALATION_TITLE;
  return b;
}

// ------------------------------------------------------------ the strip
// It shows the first SHOWN rows (SHOWN_PHONE at phone width; both 3 since
// pass 2, so the lanes start in the first screen), then one
// "Show all N" / "Show fewer" button; the choice is kept for the session.
// Hidden rows are [hidden] (not focusable, not announced). The rows are one
// Tab stop (roving tabindex): Up/Down/Home/End move between the shown rows.
// The strip sits outside #board, so keys.js's card arrows never see them.
export var PHONE_QUERY = "(max-width: 640px)"; // phone.js's breakpoint
export var SHOWN = 3, SHOWN_PHONE = 3;
var KEY = "pm-needs-expanded";
var mq = window.matchMedia ? window.matchMedia(PHONE_QUERY) : null;
var expanded = false;
try { expanded = window.sessionStorage.getItem(KEY) === "1"; } catch (e) { /* ignore */ }
var rove = null;   // task id of the rows' Tab stop
var last = null;   // the last render's arguments, for a width change or toggle
export function openSkillQuestion(run) {
  var row = document.querySelector('#needs-strip .needs-row[data-id="skill:' + run + '"]');
  if (!row) return false;
  if (row.closest("li").hidden) { expanded = true; rerender(); }
  if (row.getAttribute("aria-expanded") !== "true") row.click();
  else row.closest("li").querySelector(".skill-answer-field")?.focus();
  return true;
}

var bound = null;  // the strip the listeners are on

// How many of `n` ranked rows are shown: all when expanded or few enough.
export function shownCount(n, phone, open) {
  return open ? n : Math.min(n, phone ? SHOWN_PHONE : SHOWN);
}

function shownRows(strip) {
  return Array.prototype.slice.call(strip.querySelectorAll(".needs-list > li:not([hidden]) > .needs-row"));
}

function applyRoving(strip) {
  var rows = shownRows(strip), stop = null;
  rows.forEach(function (b) { if (b.dataset.id === rove) stop = b; });
  stop = stop || rows[0];
  strip.querySelectorAll(".needs-row").forEach(function (b) { b.tabIndex = b === stop ? 0 : -1; });
  return stop;
}

function onKey(e) {
  var b = e.target, k = e.key;
  if (!b.classList || !b.classList.contains("needs-row") || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (k !== "ArrowDown" && k !== "ArrowUp" && k !== "Home" && k !== "End") return;
  e.preventDefault();
  e.stopPropagation();
  var rows = shownRows(bound), at = rows.indexOf(b);
  var next = k === "Home" ? rows[0] : k === "End" ? rows[rows.length - 1] : rows[at + (k === "ArrowDown" ? 1 : -1)];
  if (next) {
    next.focus({ preventScroll: true });
    // Scroll the question and its choices into view with the focused title.
    // An open form can be taller than the viewport, so scroll to its title.
    var row = next.parentElement;
    var target = row.classList.contains("is-open") ? next : row;
    target.scrollIntoView({ block: "nearest" });
  }
}

function onFocus(e) {
  var b = e.target;
  if (!b.classList || !b.classList.contains("needs-row") || b.dataset.id === rove) return;
  rove = b.dataset.id;
  applyRoving(bound);
}

function bind(strip) {
  if (bound === strip) return;
  bound = strip;
  strip.addEventListener("keydown", onKey);
  strip.addEventListener("focusin", onFocus);
}

function rerender() {
  if (last && last.strip.isConnected) renderNeedsStrip(last.strip, last.tasks, last.open);
}

if (mq) {
  if (mq.addEventListener) mq.addEventListener("change", rerender);
  else if (mq.addListener) mq.addListener(rerender);
}

// The strip's nodes, kept across renders: the heading, the list, the
// "Show all" button and one row per task id ({key, li, b}), so a row whose
// task didn't change keeps its node (focus, hover) when the strip re-renders.
var head = null, count = null, list = null, more = null, rows = {};

function moreButton(n) {
  if (!more) {
    more = el("button", "needs-more");
    more.type = "button";
    more.id = "needs-more";
    more.setAttribute("aria-controls", "needs-list");
    more.addEventListener("click", function () {
      expanded = !expanded;
      try { window.sessionStorage.setItem(KEY, expanded ? "1" : ""); } catch (e) { /* ignore */ }
      rerender();
      more.focus({ preventScroll: true });
    });
    // About to open: every question now, so the rows don't wait.
    var soon = function () { if (!expanded) loadFull(); };
    more.addEventListener("pointerenter", soon);
    more.addEventListener("focus", soon);
  }
  var text = expanded ? "Show fewer" : "Show all " + n;
  if (more.textContent !== text) more.textContent = text;
  more.setAttribute("aria-expanded", expanded ? "true" : "false");
  return more;
}

function shell() {
  if (head) return;
  head = el("h2", "needs-strip-title", "Needs you");
  head.id = "needs-strip-title";
  count = el("span", "count", "");
  head.append(count);
  list = el("ol", "needs-list");
  list.id = "needs-list";
}

// Fill the strip with `tasks` (already filtered to the ones needing you),
// ranked like the CLI, each as its question (needs-ask-data.js), then the
// squad leads' and the assistant's questions, then the answers you sent.
// Empty: the strip has no children and stays hidden. Rows are reconciled
// by task id (reconcile.js), so focus on a kept row stays; focus on a row
// or receipt that was rebuilt goes to its new node, and on one that was
// hidden or removed to the Tab stop; after Send and Undo it goes where
// needs-focus.js says.
export function renderNeedsStrip(strip, tasks, open) {
  last = { strip: strip, tasks: tasks, open: open };
  bind(strip);
  var mark = focusMark(strip);
  var on = strip.id !== "needs-strip" || state.view === "board";
  var entries = on ? entriesFor(tasks) : [];
  var sent = on && data.loaded ? receipts() : null;
  if (on && tasks.length + entries.length) $("needs-count").textContent = String(entries.length);
  if (!entries.length && !sent) {
    strip.hidden = true;
    rows = {};
    syncChildren(strip, []);
    restoreFocus(strip, mark, { rows: rows });
    return;
  }
  shell();
  var shown = shownCount(entries.length, !!mq && mq.matches, expanded);
  if (count.textContent !== String(entries.length)) count.textContent = String(entries.length);
  var next = {};
  var lis = entries.map(function (en, i) {
    var r = rowFor(en.t, open, en);
    next[en.id] = r;
    if (r.li.hidden !== (i >= shown)) r.li.hidden = i >= shown;
    return r.li;
  });
  rows = next;
  syncChildren(list, lis);
  var want = [head];
  if (entries.length) want.push(list); else want.push(done || (done = doneLine()));
  if (entries.length > shownCount(entries.length, !!mq && mq.matches, false)) want.push(moreButton(entries.length));
  if (sent) want.push(sent);
  syncChildren(strip, want);
  strip.hidden = false;
  var stop = applyRoving(strip);
  restoreFocus(strip, mark, { rows: rows, more: more, sent: sent, stop: stop, head: head });
}

// The tasks the strip lists, ranked, without the ones you answered or kept.
function ranked(tasks) {
  var kept = {};
  data.kept.forEach(function (id) { kept[id] = true; });
  return tasks.filter(function (t) { return !kept[t.id]; }).sort(byNeedsRank);
}

// The task rows whose question the strip shows: the first ones, or all
// once "Show all" was pressed. Their questions are asked for by id
// (needs-ask-data.js), with SLACK more in case some turn out kept.
var SLACK = 2;
function shownTasks(list, extra) {
  return expanded ? list : list.slice(0, shownCount(list.length, !!mq && mq.matches, false) + (extra || 0));
}
stripRows(function (all) {
  var list = last ? ranked(last.tasks) : [];
  return (all ? list : shownTasks(list, SLACK)).map(function (t) { return t.id; });
});

// [{id, t, item}]: the tasks first (ranked), then the questions that are
// not about one task (on the board of every squad, or that squad's).
var asked = null, done = null;
function entriesFor(tasks) {
  var list = ranked(tasks), rows = shownTasks(list);
  var sig = rows.map(function (t) { return t.id; }).join(",") + "|" +
    tasks.map(function (t) { return t.id + "@" + t.updated; }).join(",");
  if (!freshFor(tasks, rows) && sig !== asked) { asked = sig; reload(); }
  var out = list.map(function (t) {
    return { id: t.id, t: t, item: data.byTask[t.id] || null };
  });
  var squad = state.squad && state.squad !== ALL ? state.squad : null;
  data.items.forEach(function (i) {
    if (i.task || (squad && i.squad !== squad)) return;
    out.push({ id: i.key, t: null, item: i });
  });
  return out;
}

var sentBox = null, sentSig = null;
function receipts() {
  var sig = JSON.stringify([state.project, data.answered]);
  if (sig === sentSig) return sentBox;
  sentSig = sig;
  sentBox = receiptList(data.answered, ctx);
  return sentBox;
}

var ctx = {
  openItem: function (item, from) {
    if (item.task) { (last ? last.open : function () {})(item.task.id, from); return; }
    if (item.squad) import("/squad-thread.js").then(function (m) { m.openThread(item.squad, { from: from, question: true }); });
    else if (item.request) import("/ask.js").then(function (m) { m.openAsk({ id: item.request, project: item.project, from: from }); });
  },
  afterSend: function (item) { focusAfter("sent", item.task && item.task.id); rerender(); },
  afterUndo: function (r) { focusAfter("undo", r.task.id); rerender(); }
};

onNeedsData(function () { rerender(); });

// The kept row for an entry, or a new one when what it shows changed. The
// age label moves by itself (tickAgo); the name's "updated 5m ago" follows here.
function rowFor(t, open, en) {
  var item = en.item, task = t || {};
  var key = JSON.stringify([t && t.title, t && t.priority, t && t.status, t && t.owner, t && t.updated,
                            t && needsReason(t), t && reasonKey(t), t ? !!state.pending[t.id] : false,
                            state.project === ALL && (t ? t.project : item.project),
                            item && [item.key, item.ask_id, item.asker.label, item.question, item.read_only,
                                     item.questions.map(function (q) { return q.options.map(function (o) { return o.label; }); })]]);
  var r = rows[en.id];
  if (!r || r.key !== key) {
    var li = el("li");
    var b = row(task, item, function (id, from) { (last ? last.open : open)(id, from); });
    li.append(b);
    fillRow(li, b, item, ctx);
    r = { key: key, li: li, b: b };
  }
  label(r.b, task, item);
  return r;
}

function label(b, t, item) {
  var age = t.updated ? ago(t.updated) : "";
  var what = item ? ", " + askLine(item) : "";
  var name = t.id ? (t.priority ? t.priority + " " : "") + (t.title || "Untitled task") + ", " +
             needsReason(t) + what + (age ? ", updated " + age : "") : (item ? itemName(item) : "");
  if (b.getAttribute("aria-label") !== name) b.setAttribute("aria-label", name);
}

// A row with no task (a squad's question, a request, a setup) is named as a
// task row is: its title (the squad's name), its badge, then the question.
function itemName(item) {
  var badge = badgeFor(item, null);
  return [titleOf(item), badge ? badge.textContent : "", askLine(item)].filter(Boolean).join(", ");
}

function titleOf(item) {
  if (item.kind === "skill" || item.kind === "skill_schedule") return item.context;
  if (item.kind === "setup" && item.source) return item.source;
  if (item.squad) return "Squad " + item.squad;
  if (item.request) return item.context || "Your request #" + item.request;
  return "";
}

// A row with no priority (a squad's question, a request) keeps the priority
// column with a neutral marker, so the titles line up: a priority-sized box
// (its hidden "P0" gives it a priority's width in any theme) holding the
// person icon (css/895-board-nits.css). Decoration: the row's name says it.
function askMark() {
  var m = el("span", "pri pri-ask", "P0");
  m.setAttribute("aria-hidden", "true");
  return m;
}

function row(t, item, open) {
  var b = el("button", "needs-row");
  b.type = "button";
  b.dataset.id = t.id || item.key;
  b.dataset.reason = t.id ? reasonKey(t) : "you";
  b.tabIndex = -1; // applyRoving() picks the one Tab stop
  b.setAttribute("aria-haspopup", "dialog");
  if (state.pending[t.id]) b.classList.add("saving");
  var title = t.id ? t.title || "Untitled task" : titleOf(item);
  if (t.priority) b.append(el("span", "pri " + t.priority, t.priority));
  else b.append(askMark());
  b.append(el("span", "needs-row-title", title));
  var meta = el("span", "needs-row-meta");
  meta.append(t.id ? badge(t) : badgeFor(item, null));
  var proj = t.project || (item && item.project);
  if (state.project === ALL && proj) meta.append(el("span", "proj", proj));
  var ts = t.updated || (item && item.since);
  var age = ts ? ago(ts) : "";
  if (age) {
    var time = el("time", "needs-age", age);
    time.dateTime = ts;
    if (t.updated) time.dataset.ts = t.updated; // tickAgo() (reconcile.js)
    else time.dataset.ts = ts;
    time.title = (t.id ? "Updated " : "Asked ") + when(ts);
    meta.append(time);
  }
  b.append(meta);
  // No question yet (still loading): the row opens the task, as before.
  if (!item) b.addEventListener("click", function () { open(t.id, b); });
  return b;
}
