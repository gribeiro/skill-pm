// PM local board: writing a batch of edits (board-bulk-edit).
//   - batchEdit(ids, changes): the same change to several tasks, through
//     POST /api/tasks/batch (one call per project and change set). It is
//     optimistic like detail.js's edit(): the cards change at once, and the
//     tasks the server refused go back and are named in the message
//     ("Moved 4 tasks to Review; 1 refused: <title>: <reason>");
//   - a batch that moves 10 or more tasks, or tasks in progress with a
//     worker running, first asks in the selection bar (setConfirm(), from
//     bulk-bar.js): moving a card is an instruction to the project manager;
//   - one Undo (undo.js's undoable(): the toast's button, Ctrl/Cmd+Z) puts
//     every task back, skipping and naming those that changed again since.
import { LANE_LABEL, api, feature, findTask, state, ui } from "/core.js";
import { runKey } from "/runs.js";
import { say, undoable } from "/undo.js";
import {
  calls, changedSince, confirmText, count, needsConfirm, phrase, plan, refusedText,
  reverse, sprintText, summary, taskName
} from "/bulk-model.js";

var confirmFn = null, seq = 0;

// bulk-bar.js: confirm(text, okLabel, go) shows the question in the bar.
export function setConfirm(fn) { confirmFn = fn; }

// A worker is running on `t` (runs.js: an open run).
export function liveRun(t) {
  var k = runKey(t);
  return !!(k && k[0]);
}

function byId(list) {
  var out = {};
  list.forEach(function (t) { out[t.id] = t; });
  return out;
}

// Who a sentence is about: the title of one task, else "4 tasks".
function who(entries) { return entries.length === 1 ? entries[0].title : count(entries.length); }

// Same as the value already there: "All 3 tasks already have priority P0".
function nothingText(tasks, changes) {
  var c = typeof changes === "function" ? {} : changes, k = Object.keys(c)[0];
  var all = tasks.length === 1 ? taskName(tasks[0]) + " already has" : "All " + count(tasks.length) + " already have";
  if (k === "status") return all + " status " + (LANE_LABEL[c.status] || c.status);
  if (k === "labels_add") return all + " label " + c.labels_add.join(", ");
  if (k === "labels_remove") return (tasks.length === 1 ? taskName(tasks[0]) + " has" : "None of the " + count(tasks.length) + " has") + " label " + c.labels_remove.join(", ");
  if (k === "sprint") return all + (c.sprint ? (/^sprint\b/i.test(sprintText(c.sprint)) ? " " : " sprint ") + sprintText(c.sprint) : " no sprint");
  return k ? all + " " + k + " " + c[k] : "Nothing to change";
}

// ------------------------------------------------------------ writing

// Apply `entries` now, send them, and roll back what the server refused.
// Resolves to {ok: [entry], refused: [{title, error, entry}], network}
// (network: api.js's sentence when a call got no answer; its tasks go back
// without a refused row each).
function send(entries) {
  var token = "bulk-" + (++seq);
  entries.forEach(function (e) {
    var t = findTask(e.id);
    if (!t) return;
    state.pending[e.id] = Object.assign(state.pending[e.id] || {}, e.after);
    state.pendingSeq[e.id] = token;
    delete state.errors[e.id];
    Object.assign(t, e.after);
  });
  if (ui.render) ui.render();
  var ok = [], refused = [], network = null;
  var byEntry = {};
  entries.forEach(function (e) { byEntry[e.project + "\n" + e.slug] = e; });
  function settle(e) {
    if (state.pendingSeq[e.id] === token) { delete state.pending[e.id]; delete state.pendingSeq[e.id]; }
  }
  function back(e, error) {
    settle(e);
    var t = findTask(e.id);
    // Only the fields that still hold this batch's values.
    if (t) Object.keys(e.after).forEach(function (k) {
      if (JSON.stringify(t[k]) === JSON.stringify(e.after[k])) t[k] = e.before[k];
    });
    if (error !== null) refused.push({ title: e.title, error: error, entry: e });
  }
  return Promise.all(calls(entries).map(function (c) {
    var body = { project: c.project, slugs: c.slugs, changes: c.changes };
    return api("POST", "/api/tasks/batch", body).then(function (res) {
      ((res && res.updated) || []).forEach(function (row) {
        var e = byEntry[c.project + "\n" + row.slug];
        if (!e) return;
        settle(e);
        var t = findTask(e.id);
        if (t && row.id === e.id && state.pendingSeq[e.id] === undefined) Object.assign(t, row);
        ok.push(e);
      });
      ((res && res.refused) || []).forEach(function (r) {
        var e = byEntry[c.project + "\n" + r.slug];
        if (e) back(e, r.error || "refused");
      });
    }, function (err) {
      // No answer (api.js: err.network): one sentence, not one per task.
      if (err.network) network = err.message;
      c.slugs.forEach(function (slug) { back(byEntry[c.project + "\n" + slug], err.network ? null : err.message); });
    });
  })).then(function () {
    if (ui.render) ui.render();
    if (ui.renderDetail) ui.renderDetail();
    return { ok: ok, refused: refused, network: network };
  });
}

// The same change to tasks `ids`. changes: {status?, priority?, owner?,
// sprint?, labels_add?, labels_remove?}, or function(task) -> such an object.
// opts.confirmed skips the bar's question; opts.note ends the message.
export function batchEdit(ids, changes, opts) {
  opts = opts || {};
  var tasks = ids.map(findTask).filter(Boolean);
  if (!tasks.length) return Promise.resolve(null);
  var p = plan(tasks, changes);
  if (!p.entries.length) {
    say(nothingText(tasks, changes) + (opts.note ? "; " + opts.note : ""));
    return Promise.resolve(null);
  }
  var c = !opts.confirmed && confirmFn ? needsConfirm(p.entries, byId(tasks), liveRun) : null;
  if (c) {
    return new Promise(function (resolve) {
      confirmFn(confirmText(c, LANE_LABEL), "Move " + count(c.n), function (yes) {
        if (!yes) { say("Didn't move the " + count(c.n)); resolve(null); return; }
        resolve(batchEdit(ids, changes, Object.assign({}, opts, { confirmed: true })));
      });
    });
  }
  return send(p.entries).then(function (r) {
    if (r.network && !r.ok.length && !r.refused.length) { say(r.network); return r; }
    var parts = [];
    if (r.ok.length) parts.push(phrase(summary(r.ok), who(r.ok), LANE_LABEL));
    else parts.push("Couldn't change " + who(p.entries));
    if (r.refused.length) parts.push(refusedText(r.refused));
    if (opts.note) parts.push(opts.note);
    var msg = parts.join("; ") + (r.network ? ". " + r.network : "");
    if (r.ok.length) undoable(msg, function () { return undoBatch(r.ok); }, r.ok[0].id);
    else say(msg);
    return r;
  });
}

// Undo: put back every task of the batch that still holds what it wrote.
function undoBatch(done) {
  var skipped = [], back = [];
  done.forEach(function (e) {
    var t = findTask(e.id);
    if (!t) { skipped.push(e.title + " isn't on this board any more"); return; }
    var k = changedSince(t, e);
    if (k) skipped.push(taskName(t) + " changed since (" + k + (k === "labels" ? "" : " is now " + (k === "status" ? LANE_LABEL[t[k]] || t[k] : t[k] || "none")) + ")");
    else back.push(reverse(e));
  });
  var skip = skipped.length ? "skipped " + skipped.join("; ") : "";
  if (!back.length) { say("Can't undo: " + skipped.join("; ")); return Promise.resolve(); }
  return send(back).then(function (r) {
    if (r.network && !r.ok.length && !r.refused.length) { say(r.network); return; }
    var parts = [];
    if (r.ok.length) parts.push(phrase(summary(r.ok), who(r.ok), LANE_LABEL, true));
    if (r.refused.length) parts.push("couldn't put back " + r.refused.map(function (x) { return x.title + ": " + x.error; }).join("; "));
    if (skip) parts.push(skip);
    var s = parts.join("; ") + (r.network ? ". " + r.network : "");
    say(s.charAt(0).toUpperCase() + s.slice(1), r.ok.length ? r.ok[0].id : null);
  });
}

feature({ name: "bulk-write", order: 361 });
