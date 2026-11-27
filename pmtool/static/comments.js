// PM local board: the detail sheet's Activity thread. It replaces the
// "Recent events" list with one timeline, oldest first: the task's events
// (detail.js fetches and pages them; feed.js's sentences), its comments and
// its runs, where a review verdict (`pm run finish --verdict`) shows as the
// PM's entry. Comments come from GET /api/comments/<project>/<slug>; the box
// under the thread posts as "you" (Cmd/Ctrl+Enter), and your own comments
// have Edit and Delete. Bodies are rendered as text (comment-text.js).
// Typed text is a per-task draft in sessionStorage and the box is never
// re-rendered, so polls don't touch it.
import { $, ago, api, el, enc, errorText, feature, findTask, state, ui, when } from "/core.js";
import { isAlert, sentence } from "/feed.js";
import { richText } from "/comment-text.js";

var AUTHOR = { you: "You", pm: "PM", worker: "Worker" };
var AUTHOR_LONG = { you: "you", pm: "the PM", worker: "a worker" };
var SHOWN_ELSEWHERE = { comment_add: 1, comment_edit: 1 }; // the comment itself is in the thread
var DRAFT = "pm.comment-draft.";
var MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");

var list, box, stateEl, liveEl;
var cur = null;     // {id, project, slug} the thread is for
var data = null;    // {comments, runs} of cur, or null while loading
var loadError = "";
var seq = 0;        // drops stale thread fetches
var newest = 0;     // highest comment id seen on cur (for "new comment" announcements)
var nodes = {};     // item key -> {sig, li}
var posting = false;

function readDraft(id) { try { return sessionStorage.getItem(DRAFT + id) || ""; } catch (e) { return ""; } }
function writeDraft(id, v) {
  try { if (v) sessionStorage.setItem(DRAFT + id, v); else sessionStorage.removeItem(DRAFT + id); } catch (e) { /* ignore */ }
}

function timeEl(ts) {
  var tm = el("time", null, ago(ts));
  tm.dateTime = ts || "";
  tm.dataset.ts = ts || ""; // tickAgo() (reconcile.js)
  tm.title = when(ts);
  return tm;
}

// ------------------------------------------------------------ data

// Called when the sheet shows another task (or the same one again).
function follow() {
  var id = state.openId, t = id && findTask(id);
  if (!t) return false;
  if (!cur || cur.id !== id) {
    cur = { id: id, project: t.project, slug: t.slug };
    data = null;
    loadError = "";
    newest = 0;
    nodes = {};
    list.textContent = "";
    box.value = readDraft(id);
    stateEl.textContent = "";
    fetchThread();
  }
  return true;
}

export function fetchThread() {
  if (!cur) return Promise.resolve();
  var mine = ++seq, c = cur;
  return api("GET", "/api/comments/" + enc(c.project) + "/" + enc(c.slug)).then(function (d) {
    if (mine !== seq || cur !== c) return;
    var first = data === null;
    data = { comments: (d && d.comments) || [], runs: (d && d.runs) || [] };
    loadError = "";
    var fresh = data.comments.filter(function (x) { return x.id > newest && x.author !== "you"; });
    data.comments.forEach(function (x) { if (x.id > newest) newest = x.id; });
    if (!first && fresh.length) {
      var x = fresh[fresh.length - 1];
      say("New comment from " + AUTHOR_LONG[x.author] + ": " + x.body.replace(/\s+/g, " ").slice(0, 140));
    }
    renderThread();
  }, function (err) {
    if (mine !== seq || cur !== c) return;
    loadError = err.status === 404 ? "" : errorText("Couldn't load comments: ", err);
    renderThread();
  });
}

function say(msg) {
  liveEl.textContent = "";
  setTimeout(function () { liveEl.textContent = msg; }, 60);
}

// Everything in the thread, oldest first: [{key, ts, rank, n, sig, make}].
function items() {
  var out = [];
  state.detailEvents.forEach(function (ev) {
    if (SHOWN_ELSEWHERE[ev.kind]) return;
    out.push({ key: "e" + ev.id, ts: ev.ts, rank: 0, n: ev.id, sig: ev.id,
               make: function () { return eventItem(ev); } });
  });
  if (!data) return out;
  data.runs.forEach(function (r) {
    var start = { kind: "run_start", ts: r.started, task_id: cur.id, project: cur.project,
                  data: { run: r.run, model: r.model, note: r.note } };
    out.push({ key: "rs" + r.run, ts: r.started, rank: 1, n: r.run, sig: JSON.stringify(start.data),
               make: function () { return eventItem(start); } });
    if (!r.finished) return;
    var fin = { kind: "run_finish", ts: r.finished, task_id: cur.id, project: cur.project,
                data: { run: r.run, outcome: r.outcome, seconds: r.seconds } };
    out.push({ key: "rf" + r.run, ts: r.finished, rank: 1, n: r.run,
               sig: JSON.stringify([fin.data, r.verdict]),
               make: function () { return r.verdict ? verdictItem(r) : eventItem(fin); } });
  });
  data.comments.forEach(function (c) {
    out.push({ key: "c" + c.id, ts: c.created, rank: 2, n: c.id,
               sig: JSON.stringify([c.body, c.edited]), make: function () { return commentItem(c); } });
  });
  return out.sort(function (a, b) {
    return (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0) || a.rank - b.rank || a.n - b.n;
  });
}

// ------------------------------------------------------------ rendering

function eventItem(ev) {
  var t = findTask(cur.id);
  var li = el("li", "th-event");
  if (isAlert(ev)) li.dataset.tone = "alert";
  li.append(sentence("ev-text", ev, t && t.title), timeEl(ev.ts));
  return li;
}

function head(author, ts, extra) {
  var h = el("div", "th-head");
  var b = el("span", "author-badge", AUTHOR[author] || author);
  b.dataset.author = author;
  h.append(b);
  if (extra) h.append(el("span", "th-what", extra));
  h.append(timeEl(ts));
  return h;
}

function bodyEl(text) {
  return richText(el("p", "th-body"), text, cur.project, cur.id, function (id) {
    if (ui.openDetail) ui.openDetail(id, null, true);
  });
}

function verdictItem(r) {
  var li = el("li", "th-comment th-verdict");
  li.dataset.author = "pm";
  li.append(head("pm", r.finished, "Review verdict, run " + r.run + ": " + (r.outcome || "")), bodyEl(r.verdict));
  return li;
}

function commentItem(c) {
  var li = el("li", "th-comment");
  li.dataset.author = c.author;
  li.dataset.comment = String(c.id);
  var h = head(c.author, c.created, c.edited ? "edited" : "");
  if (c.edited) h.lastChild.previousSibling.title = "Edited " + when(c.edited);
  li.append(h, bodyEl(c.body));
  if (c.author === "you") {
    var acts = el("div", "th-actions");
    var edit = el("button", "link", "Edit"), del = el("button", "link", "Delete");
    edit.type = del.type = "button";
    edit.dataset.act = "edit";
    del.dataset.act = "delete";
    edit.setAttribute("aria-label", "Edit your comment from " + ago(c.created));
    del.setAttribute("aria-label", "Delete your comment from " + ago(c.created));
    edit.addEventListener("click", function () { startEdit(li, c); });
    del.addEventListener("click", function () { askDelete(li, c); });
    acts.append(edit, del);
    li.append(acts);
  }
  return li;
}

// Called by detail.js whenever the sheet's events change, and after each
// thread fetch or write. Reuses unchanged rows, so focus and an open edit
// box survive.
export function renderThread() {
  if (!list || !follow()) return;
  var all = items(), keep = {}, next = [];
  all.forEach(function (it) {
    var c = nodes[it.key];
    if (!c || (c.sig !== it.sig && !c.li.dataset.busy)) c = { sig: it.sig, li: it.make() };
    keep[it.key] = c;
    next.push(c.li);
  });
  nodes = keep;
  if (!next.length) next.push(el("li", "muted th-empty", data || loadError ? "No activity yet" : "Loading…"));
  if (loadError) next.push(el("li", "muted th-empty", loadError));
  var active = document.activeElement, had = active && list.contains(active);
  next.forEach(function (li, i) {
    if (list.children[i] !== li) list.insertBefore(li, list.children[i] || null);
  });
  while (list.children.length > next.length) list.lastChild.remove();
  if (had && active.isConnected && document.activeElement !== active) active.focus({ preventScroll: true });
  else if (had && !active.isConnected) box.focus({ preventScroll: true });
}

// ------------------------------------------------------------ writes

function path(c) {
  return "/api/comments/" + enc(cur.project) + "/" + enc(cur.slug) + (c ? "/" + c.id : "");
}

function modEnter(e) { return e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing; }

function post() {
  var text = box.value.trim();
  if (!cur || posting) return;
  if (!text) { stateEl.textContent = "Write a comment first."; return; }
  var c = cur;
  posting = true;
  stateEl.textContent = "Posting…";
  api("POST", path(), { body: text }).then(function (made) {
    writeDraft(c.id, "");
    if (cur !== c) return;
    box.value = "";
    stateEl.textContent = "Comment posted";
    if (data && made) {
      data.comments.push(made);
      if (made.id > newest) newest = made.id;
    }
    renderThread();
  }, function (err) {
    if (cur === c) stateEl.textContent = errorText("Not posted: ", err);
  }).then(function () { posting = false; });
}

// Swap the body for a text box; Save (or Cmd/Ctrl+Enter) or Cancel (Esc).
function startEdit(li, c) {
  if (li.dataset.busy) return;
  li.dataset.busy = "edit";
  var body = li.querySelector(".th-body"), acts = li.querySelector(".th-actions");
  var form = el("div", "th-edit");
  var ta = el("textarea");
  ta.rows = Math.min(8, Math.max(2, c.body.split("\n").length));
  ta.value = c.body;
  ta.setAttribute("aria-label", "Edit your comment");
  var save = el("button", null, "Save"), cancel = el("button", null, "Cancel");
  save.type = cancel.type = "button";
  var msg = el("span", "muted small");
  msg.setAttribute("role", "status");
  var row = el("div", "row");
  row.append(cancel, save, msg);
  form.append(ta, row);
  body.hidden = acts.hidden = true;
  li.append(form);
  ta.focus();
  function done(changed) {
    delete li.dataset.busy;
    form.remove();
    body.hidden = acts.hidden = false;
    if (changed) renderThread();
    var again = (nodes["c" + c.id] || {}).li;
    var btn = again && again.querySelector('[data-act="edit"]');
    if (btn) btn.focus(); else box.focus();
  }
  function submit() {
    var text = ta.value.trim();
    if (!text) { msg.textContent = "A comment can't be empty; delete it instead."; return; }
    if (text === c.body) { done(false); return; }
    msg.textContent = "Saving…";
    api("PUT", path(c), { body: text }).then(function (after) {
      if (data) data.comments = data.comments.map(function (x) { return x.id === c.id ? after : x; });
      done(true);
      say("Comment saved");
    }, function (err) { msg.textContent = errorText("Not saved: ", err); });
  }
  save.addEventListener("click", submit);
  cancel.addEventListener("click", function () { done(false); });
  ta.addEventListener("keydown", function (e) {
    if (modEnter(e)) { e.preventDefault(); submit(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(false); }
  });
}

// Ask inline: "Delete this comment?" [Delete] [Keep].
function askDelete(li, c) {
  if (li.dataset.busy) return;
  li.dataset.busy = "delete";
  var acts = li.querySelector(".th-actions");
  var ask = el("div", "th-confirm row");
  var q = el("span", null, "Delete this comment?");
  var yes = el("button", "danger", "Delete"), no = el("button", null, "Keep");
  yes.type = no.type = "button";
  var msg = el("span", "muted small");
  msg.setAttribute("role", "status");
  ask.append(q, yes, no, msg);
  acts.hidden = true;
  li.append(ask);
  no.focus();
  function keep() {
    delete li.dataset.busy;
    ask.remove();
    acts.hidden = false;
    var b = acts.querySelector('[data-act="delete"]');
    if (b) b.focus();
  }
  yes.addEventListener("click", function () {
    msg.textContent = "Deleting…";
    api("DELETE", path(c)).then(function () {
      if (data) data.comments = data.comments.filter(function (x) { return x.id !== c.id; });
      box.focus({ preventScroll: true });
      renderThread();
      say("Comment deleted");
    }, function (err) { msg.textContent = errorText("Not deleted: ", err); });
  });
  no.addEventListener("click", keep);
  ask.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); keep(); }
  });
}

// ------------------------------------------------------------ wiring

// A poll's events: refetch the open task's thread when they touch it.
function onEvents(events) {
  if (!cur || state.openId !== cur.id) return;
  if (events.some(function (e) { return e.task_id === cur.id && /^(comment|run)_/.test(e.kind); })) fetchThread();
}

function bindThread() {
  var events = $("detail-events"), section = events.closest("section");
  var h = section.querySelector("h3");
  h.id = "detail-thread-h";
  h.textContent = "Activity";
  events.hidden = true; // detail.js still fills it; the thread shows its events
  list = el("ol", "thread");
  list.id = "detail-thread";
  list.setAttribute("aria-labelledby", h.id);
  var more = $("detail-events-more");
  more.textContent = "Show older events";
  section.insertBefore(more.parentNode, events); // older entries are at the top
  events.after(list);

  var form = el("form", "comment-form");
  form.id = "comment-form";
  var label = el("label", "sr-only", "Add a comment");
  label.htmlFor = "comment-new";
  box = el("textarea");
  box.id = "comment-new";
  box.dataset.draft = "kept"; // stale.js: sessionStorage keeps it across a reload
  box.rows = 3;
  box.placeholder = "Add a comment for the PM";
  box.setAttribute("aria-describedby", "comment-hint");
  box.setAttribute("aria-keyshortcuts", MAC ? "Meta+Enter" : "Control+Enter");
  var send = el("button", "primary", "Comment");
  send.type = "submit";
  var hint = el("span", "muted small");
  hint.id = "comment-hint";
  hint.append(el("kbd", null, MAC ? "⌘" : "Ctrl"), " + ", el("kbd", null, "Enter"), " to post");
  stateEl = el("span", "muted small");
  stateEl.setAttribute("role", "status");
  var row = el("div", "row");
  row.append(send, hint, stateEl);
  form.append(label, box, row);
  liveEl = el("span", "sr-only");
  liveEl.setAttribute("role", "status"); // polite; the page-level region is outside the modal
  section.append(form, liveEl);

  form.addEventListener("submit", function (e) { e.preventDefault(); post(); });
  box.addEventListener("keydown", function (e) { if (modEnter(e)) { e.preventDefault(); post(); } });
  box.addEventListener("input", function () {
    if (cur) writeDraft(cur.id, box.value);
    if (stateEl.textContent && !posting) stateEl.textContent = "";
  });
  $("detail").addEventListener("close", function () {
    cur = null;
    data = null;
    nodes = {};
    list.textContent = "";
  });
}

feature({ name: "task-comments", order: 260, bind: bindThread, onEvents: onEvents,
          ui: { renderThread: renderThread } });
