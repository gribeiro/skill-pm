// PM local board: the task detail sheet (a modal <dialog>).
import {
  $, LANES, LANE_LABEL, OWNERS, PRIORITIES, ago, api, boardEl, cssEscape, el,
  enc, errorText, feature, findTask, isEscalation, needsYou, showNotice, state, ui, when
} from "/core.js";
import { ESCALATION_TITLE, needsReason, reasonKey } from "/needs.js";
import { isAlert, sentence } from "/feed.js";
import { isRunEvent, showRuns } from "/runs.js";
import { renderDeps } from "/deps.js";
import { bindLabels, renderLabels } from "/labels.js";

var dialog = $("detail");
var writeSeq = 0;
var opener = null;   // the strip/feed row that opened the sheet, if any
var originId = null; // the task whose sheet was opened first (dependency links chain)
var shown = null;    // {id, project, slug, title, status} of the task the sheet shows
var goneLane = null; // the lane to focus when the sheet closed because its task went
var deleted = {};    // task ids a poll's task_delete events named
var EVENTS_STEP = 20, EVENTS_MAX = 200; // the server's default and maximum
var eventsLimit = EVENTS_STEP, eventsMore = false;

// A project-scoped result may refer to a task outside the current board's
// task set. Keep its fetched row in the sheet, without adding it to a lane.
var linkedTask = null;
function detailTask(id) {
  return findTask(id) || (linkedTask?.id === id ? linkedTask : null);
}
export function openLinkedTask(task, from) {
  linkedTask = task;
  openDetail(task.id, from);
}

function fillSelect(sel, values, labels) {
  if (sel.options.length) return;
  values.forEach(function (v) { sel.append(new Option(labels ? labels[v] : v, v)); });
}

// chained: opened from a dependency link in the sheet, so Esc/close still
// returns focus to whatever opened the first sheet.
export function openDetail(id, from, chained) {
  var t = detailTask(id);
  if (!t) return;
  if (!chained || !dialog.open) { opener = from || null; originId = id; }
  state.openId = id;
  state.detailEvents = [];
  eventsLimit = EVENTS_STEP;
  eventsMore = false;
  $("detail-events-more").hidden = true;
  $("detail-events-state").textContent = "";
  showRuns(null);
  $("detail-notes").value = t.notes || "";
  $("detail-notes").dataset.base = t.notes || "";
  $("detail-notes-state").textContent = "";
  renderDetail();
  renderDetailEvents(); // empty until fetchDetail(): never the previous task's thread
  if (!dialog.open) {
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
  } else if (chained) {
    dialog.scrollTop = 0;
    $("detail-title").focus(); // the clicked link is gone; land on the new title
  }
  fetchDetail();
}

function openChained(id) { openDetail(id, null, true); }

export function closeDetail() {
  if (dialog.open) {
    if (dialog.close) dialog.close(); else { dialog.removeAttribute("open"); onDialogClosed(); }
  }
}

function onDialogClosed() {
  var id = originId || state.openId;
  state.openId = null;
  originId = null;
  linkedTask = null;
  var from = opener;
  opener = null;
  if (id) {
    var sel = '[data-id="' + cssEscape(id) + '"]';
    // Back to the row it came from if it's still there (Activity feed rows are
    // kept), else the strip row (re-rendered since), else the card.
    var c = (from && from.isConnected ? from : null) ||
            (from && $("needs-strip").querySelector(".needs-row" + sel)) ||
            boardEl.querySelector(".card-title" + sel);
    // The task is gone: its lane (a region named by its heading) instead.
    if (!c && goneLane) c = boardEl.querySelector('.lane[data-status="' + cssEscape(goneLane) + '"]');
    if (c) c.focus();
  }
  goneLane = null;
}

// app.js hook: the events of one poll, before the board refetches.
export function onEvents(events) {
  events.forEach(function (e) { if (e.kind === "task_delete" && e.task_id) deleted[e.task_id] = true; });
}

// The task in the open sheet is no longer on the board (a poll dropped it,
// or its endpoint said 404): close the sheet and say why, telling a deleted
// task from one that only left this view (e.g. moved to another squad).
function taskGone(is404) {
  var s = shown;
  shown = null;
  if (!s || !dialog.open) return;
  goneLane = s.status || "backlog";
  closeDetail();
  showNotice("\u201c" + s.title + "\u201d " + (is404 || deleted[s.id] ? "was deleted" : "is no longer on this board"));
}

export function fetchDetail() {
  var id = state.openId;
  var t = id && detailTask(id);
  if (!t) return Promise.resolve();
  var limit = eventsLimit;
  var path = "/api/tasks/" + enc(t.project) + "/" + enc(t.slug) + "?events=" + limit + (ui.quietSkip ? ui.quietSkip() : "");
  return api("GET", path).then(function (data) { applyDetail(id, limit, data); }, function (err) {
    if (state.openId !== id) return;
    if (err.status === 404) { taskGone(true); return; }
    $("detail-events-state").textContent = "";
    var list = $("detail-events");
    list.replaceChildren(el("li", "muted", errorText("Couldn't load events: ", err)));
  });
}

// The poll's limit for the open task's events, and its answer from
// /api/tasks/<project>/<slug>?events=<limit>, so the sheet needn't refetch.
export function detailLimit() { return eventsLimit; }

export function applyDetail(id, limit, data) {
  var t = detailTask(id);
  if (state.openId !== id || eventsLimit !== limit || !t) return;
  if (linkedTask?.id === id && data?.task) {
    linkedTask = data.task;
    renderDetail();
  }
  // Runs get their own table, so their raw events are left out here.
  state.detailEvents = ((data && data.events) || []).filter(function (ev) { return !isRunEvent(ev); });
  eventsMore = !!(data && data.events_more);
  showRuns((data && data.runs) || [], t);
  renderDetailEvents();
}

export function renderDetail() {
  var id = state.openId;
  if (!id) return;
  var t = detailTask(id);
  if (!t) { if (shown && shown.id === id) taskGone(); return; }
  shown = { id: id, project: t.project, slug: t.slug, title: t.title || t.slug || "Untitled task", status: t.status };
  var pri = $("detail-pri");
  pri.className = "pri " + (t.priority || "");
  pri.textContent = t.priority || "";
  $("detail-title").textContent = t.title || "Untitled task";
  $("detail-id").textContent = t.project + " / " + t.slug;
  var needsEl = $("detail-needs");
  var esc = isEscalation(t);
  needsEl.hidden = !needsYou(t) && !esc;
  needsEl.textContent = needsYou(t) ? "Needs you: " + needsReason(t) : esc ? ESCALATION_TITLE : "";
  needsEl.dataset.reason = esc ? "escalation" : reasonKey(t);

  var statusSel = $("detail-status"), priSel = $("detail-priority"), ownerSel = $("detail-owner");
  fillSelect(statusSel, LANES.map(function (l) { return l[0]; }), LANE_LABEL);
  fillSelect(priSel, PRIORITIES);
  fillSelect(ownerSel, OWNERS);
  statusSel.value = t.status;
  statusSel.dataset.status = t.status; // its lane's pipeline edge (080-detail.css)
  priSel.value = t.priority;
  ownerSel.value = t.owner;
  var sprintShown = renderSprintSelect(t);
  var busy = !!state.pending[id];
  $("detail-notes-save").disabled = busy;

  var errEl = $("detail-error");
  errEl.hidden = !state.errors[id];
  errEl.textContent = state.errors[id] || "";

  $("detail-detail-wrap").hidden = !t.detail;
  $("detail-detail").textContent = t.detail || "";

  // Refresh the notes box only when the user hasn't edited it.
  var notes = $("detail-notes");
  if (notes.value === notes.dataset.base) {
    notes.value = t.notes || "";
    notes.dataset.base = notes.value;
  }

  renderDeps(t, openChained);
  renderLabels(t);

  // Status, owner and (when its select shows) sprint are edited above.
  // Mono for what you'd paste (branch, sprint, squad, id); dates are figures.
  var fields = [["Branch", t.branch || "—"]];
  if ("sprint" in t && !sprintShown) fields.push(["Sprint", t.sprint || "—"]);
  if (t.squad) fields.push(["Squad", t.squad + ((state.squadArchived || []).indexOf(t.squad) >= 0 && t.project === state.project ? " (archived)" : "")]);
  fields.push(["Created", when(t.created), "fig"], ["Updated", when(t.updated), "fig"], ["ID", t.id]);
  var dl = $("detail-fields");
  dl.textContent = "";
  fields.forEach(function (f) {
    dl.append(el("dt", null, f[0]), el("dd", f[2] || null, f[1]));
  });
}

// The Sprint select: "No sprint" plus each open sprint of the project (the
// server refuses closed ones). Hidden with no sprints loaded (e.g. "All
// projects"); returns whether it is shown.
// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

function renderSprintSelect(t) {
  var wrap = $("detail-sprint-wrap"), sel = $("detail-sprint");
  var show = !!state.sprints.length && "sprint" in t;
  wrap.hidden = !show;
  if (!show) return false;
  var opts = [["", "No sprint", false]];
  state.sprints.forEach(function (s) {
    if (s.status !== "closed") opts.push([s.name, sprintText(s.name) + (s.status === "active" ? " (active)" : ""), false]);
    else if (s.name === t.sprint) opts.push([s.name, sprintText(s.name) + " (closed)", true]);
  });
  var sig = JSON.stringify(opts);
  if (sel.dataset.sig !== sig) {
    sel.textContent = "";
    opts.forEach(function (o) {
      var opt = new Option(o[1], o[0]);
      opt.disabled = o[2];
      sel.append(opt);
    });
    sel.dataset.sig = sig;
  }
  sel.value = t.sprint || "";
  return true;
}

function renderDetailEvents() {
  if (ui.renderThread) ui.renderThread(); // comments.js: the Activity thread shows these events
  var list = $("detail-events");
  list.textContent = "";
  var more = $("detail-events-more");
  var hadFocus = document.activeElement === more;
  more.hidden = !eventsMore || eventsLimit >= EVENTS_MAX;
  if (hadFocus && more.hidden) $("detail-title").focus(); // don't drop focus to <body>
  $("detail-events-state").textContent = eventsMore && eventsLimit >= EVENTS_MAX
    ? "Showing the newest " + EVENTS_MAX + " events" : "";
  if (!state.detailEvents.length) {
    list.append(el("li", "muted", "No events yet"));
    return;
  }
  var t = detailTask(state.openId);
  state.detailEvents.forEach(function (ev) {
    // The same sentences as the Activity feed (feed.js).
    var li = el("li");
    if (isAlert(ev)) li.dataset.tone = "alert";
    li.append(sentence("ev-text", ev, t && t.title));
    var tm = el("time", null, ago(ev.ts));
    tm.dateTime = ev.ts || "";
    tm.dataset.ts = ev.ts || ""; // tickAgo() (reconcile.js)
    tm.title = when(ev.ts);
    li.append(tm);
    list.append(li);
  });
}

// ------------------------------------------------------------ writes

// Optimistic write: apply locally, POST, roll back on error. Used by the
// detail sheet and by drag and drop on the board.
export function edit(id, fields) {
  var t = detailTask(id);
  if (!t) return Promise.resolve();
  var changed = {};
  Object.keys(fields).forEach(function (k) {
    if (t[k] !== fields[k]) changed[k] = fields[k];
  });
  if (!Object.keys(changed).length) return Promise.resolve();

  var before = {};
  Object.keys(changed).forEach(function (k) { before[k] = t[k]; });
  var seq = ++writeSeq;
  state.pending[id] = Object.assign(state.pending[id] || {}, changed);
  state.pendingSeq[id] = seq;
  delete state.errors[id];
  Object.assign(t, changed);
  ui.render();
  renderDetail();

  var path = "/api/tasks/" + enc(t.project) + "/" + enc(t.slug);
  return api("POST", path, changed).then(function (after) {
    if (state.pendingSeq[id] === seq) {
      delete state.pending[id];
      delete state.pendingSeq[id];
      var cur = detailTask(id);
      if (cur && after && after.id === id) Object.assign(cur, after);
    }
  }, function (err) {
    if (state.pendingSeq[id] === seq) {
      delete state.pending[id];
      delete state.pendingSeq[id];
    }
    // Roll back only the fields that still hold this write's values.
    var cur = detailTask(id);
    if (cur) {
      Object.keys(changed).forEach(function (k) {
        if (cur[k] === changed[k]) cur[k] = before[k];
      });
    }
    var what = Object.keys(changed).join(", ");
    var msg = errorText("Couldn't update " + what + " of \u201c" + (t.title || t.slug) + "\u201d: ", err);
    state.errors[id] = msg;
    showNotice(msg);
  }).then(function () {
    ui.render();
    renderDetail();
  });
}

// ------------------------------------------------------------ wiring

export function bindDetail() {
  bindLabels(edit);
  ["status", "priority", "owner", "sprint"].forEach(function (field) {
    $("detail-" + field).addEventListener("change", function (e) {
      if (!state.openId) return;
      var f = {};
      f[field] = e.target.value;
      edit(state.openId, f);
    });
  });
  $("detail-notes").addEventListener("input", function () {
    $("detail-notes-state").textContent = "unsaved";
  });
  $("detail-notes-save").addEventListener("click", function () {
    var id = state.openId;
    if (!id) return;
    var notes = $("detail-notes");
    var value = notes.value;
    $("detail-notes-state").textContent = "saving…";
    edit(id, { notes: value }).then(function () {
      if (state.openId !== id) return;
      var t = detailTask(id);
      if (t && t.notes === value) {
        notes.dataset.base = value;
        $("detail-notes-state").textContent = "saved";
        notes.dispatchEvent(new CustomEvent("pm-draft-saved", { bubbles: true })); // stale.js: not a draft now
      } else {
        $("detail-notes-state").textContent = state.errors[id] ? "not saved" : "";
      }
    });
  });
  $("detail-events-more").addEventListener("click", function () {
    // Not disabled while loading: that would drop keyboard focus.
    if (!state.openId || $("detail-events-state").textContent) return;
    eventsLimit = Math.min(eventsLimit + EVENTS_STEP * 2, EVENTS_MAX);
    $("detail-events-state").textContent = "loading…";
    fetchDetail();
  });
  $("detail-title").tabIndex = -1;
  $("detail-close").addEventListener("click", closeDetail);
  dialog.addEventListener("close", onDialogClosed);
  dialog.addEventListener("click", function (e) {
    if (e.target === dialog) closeDetail(); // backdrop click
  });
  document.addEventListener("keydown", function (e) {
    // Fallback for browsers without a native modal <dialog>.
    if (e.key === "Escape" && dialog.open && !dialog.showModal) closeDetail();
  });
}

// Each poll's events reach the sheet after runs.js and the Activity feed.
feature({ name: "detail", order: 40, bind: bindDetail, onEvents: onEvents, onEventsOrder: 65,
          ui: { renderDetail: renderDetail, fetchDetail: fetchDetail, closeDetail: closeDetail,
                // poll.js's single-task refetches: the open sheet's events.
                detailLimit: detailLimit, applyDetail: applyDetail, openDetail: openDetail } });
