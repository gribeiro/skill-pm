// PM local board: the model behind selecting several cards (bulk-edit.js)
// and editing them together (bulk-write.js). No DOM and no imports, so the
// tests run it under node:
//   - selection(): task ids in the order they were picked, plus the anchor
//     that Shift+X, Shift+Up/Down and Shift+click extend from;
//   - plan(): what a batch changes on each task (before and after), and
//     calls(): the POST /api/tasks/batch bodies for it (one per project and
//     change set);
//   - reverse() and changedSince(): what one Undo writes back, and which
//     tasks it must leave alone because they changed again since;
//   - the sentences the toast, the announcer and the bar say.

export var SCALARS = ["status", "priority", "owner", "sprint", "model", "size"];
export var MAX_BATCH = 200; // routes/bulk_edit.py's MAX_SLUGS

// ------------------------------------------------------------ selection

export function selection() {
  // base: the ids picked before the current Shift range, so extending back
  // toward the anchor shrinks the range again.
  var ids = [], base = [], anchor = null, scope = null;
  function union(a, b) { return a.concat(b.filter(function (id) { return a.indexOf(id) < 0; })); }
  var s = {
    has: function (id) { return ids.indexOf(id) >= 0; },
    size: function () { return ids.length; },
    list: function () { return ids.slice(); },
    anchor: function () { return anchor; },
    // Pick or unpick one card; it becomes the anchor. Returns whether it is
    // now selected.
    toggle: function (id) {
      var i = ids.indexOf(id);
      if (i >= 0) ids.splice(i, 1); else ids.push(id);
      anchor = id;
      base = ids.slice();
      return i < 0;
    },
    // Pick these too (a lane's cards); returns how many were new.
    add: function (list) {
      var n = ids.length;
      ids = union(ids, list);
      base = ids.slice();
      return ids.length - n;
    },
    // The picks before the range, plus the anchor through `id` along `seq`
    // (the ids of the visually adjacent cards: one lane, or the whole
    // list). Without an anchor in `seq`, `id` is picked and becomes it.
    extend: function (seq, id) {
      var a = anchor === null ? -1 : seq.indexOf(anchor), b = seq.indexOf(id);
      if (b < 0) return;
      if (a < 0) { anchor = id; ids = union(ids, [id]); base = ids.slice(); return; }
      ids = union(base, seq.slice(Math.min(a, b), Math.max(a, b) + 1));
    },
    clear: function () { var n = ids.length; ids = []; base = []; anchor = null; return n; },
    // Drop the ids `keep(id)` says are gone; returns them.
    prune: function (keep) {
      var gone = ids.filter(function (id) { return !keep(id); });
      if (gone.length) ids = ids.filter(keep);
      base = base.filter(keep);
      if (anchor !== null && !keep(anchor)) anchor = null;
      return gone;
    },
    // The selection belongs to one project, sprint and view: a new `key`
    // clears it. Returns whether it did.
    scope: function (key) {
      var was = scope;
      scope = key;
      return was !== null && was !== key && s.clear() > 0;
    }
  };
  return s;
}

// ------------------------------------------------------------ planning

function labelsOf(t) { return Array.isArray(t.labels) ? t.labels : []; }
function sorted(a) { return a.slice().sort(); }
function same(a, b) { return JSON.stringify(sorted(a)) === JSON.stringify(sorted(b)); }
function norm(k, v) { return k === "sprint" || k === "model" || k === "size" ? v || "" : k === "status" ? v || "backlog" : v; }
export function taskName(t) { return t.title || t.slug || "Untitled task"; }

// changes: {status?, priority?, owner?, sprint?, labels_add?, labels_remove?},
// or a function(task) returning one (a drop across label rows). Returns
// {entries: [{id, project, slug, title, before, after, changes}], unchanged: [task]}:
// before/after hold only the fields that change (labels as whole sets).
export function plan(tasks, changes) {
  var entries = [], unchanged = [];
  tasks.forEach(function (t) {
    var c = typeof changes === "function" ? changes(t) : changes, before = {}, after = {}, send = {};
    SCALARS.forEach(function (k) {
      if (!(k in c) || norm(k, t[k]) === norm(k, c[k])) return;
      before[k] = k === "sprint" || k === "model" || k === "size" ? t[k] || "" : t[k];
      after[k] = send[k] = c[k];
    });
    var add = c.labels_add || [], rm = c.labels_remove || [], cur = labelsOf(t);
    if (add.length || rm.length) {
      var next = sorted(cur.concat(add.filter(function (n) { return cur.indexOf(n) < 0; }))
        .filter(function (n) { return rm.indexOf(n) < 0; }));
      if (!same(next, cur)) {
        before.labels = sorted(cur);
        after.labels = next;
        if (add.length) send.labels_add = sorted(add);
        if (rm.length) send.labels_remove = sorted(rm);
      }
    }
    if (Object.keys(after).length) {
      entries.push({ id: t.id, project: t.project, slug: t.slug, title: taskName(t),
                     before: before, after: after, changes: send });
    } else unchanged.push(t);
  });
  return { entries: entries, unchanged: unchanged };
}

// The request bodies: entries with the same project and changes share one
// call, at most MAX_BATCH slugs each. [{project, slugs, changes, ids}]
export function calls(entries) {
  var by = {}, out = [];
  entries.forEach(function (e) {
    var k = e.project + "\n" + JSON.stringify(e.changes);
    var c = by[k];
    if (!c || c.slugs.length >= MAX_BATCH) {
      c = by[k] = { project: e.project, slugs: [], changes: e.changes, ids: [] };
      out.push(c);
    }
    c.slugs.push(e.slug);
    c.ids.push(e.id);
  });
  return out;
}

// The entry that puts `e` back: after and before swapped, and changes that
// write the old values (labels: re-add what was removed, remove what was added).
export function reverse(e) {
  var changes = {};
  SCALARS.forEach(function (k) { if (k in e.before) changes[k] = e.before[k] || ""; });
  if (e.before.labels) {
    var was = e.before.labels, now = e.after.labels;
    var add = was.filter(function (n) { return now.indexOf(n) < 0; });
    var rm = now.filter(function (n) { return was.indexOf(n) < 0; });
    if (add.length) changes.labels_add = add;
    if (rm.length) changes.labels_remove = rm;
  }
  return { id: e.id, project: e.project, slug: e.slug, title: e.title,
           before: e.after, after: e.before, changes: changes };
}

// The first field of task `t` that no longer holds what batch entry `e`
// wrote (a worker, the PM or another tab changed it since), or null.
export function changedSince(t, e) {
  for (var k in e.after) {
    if (k === "labels" ? !same(labelsOf(t), e.after.labels) : norm(k, t[k]) !== norm(k, e.after[k])) return k;
  }
  return null;
}

// Whether a batch needs a second look in the bar: it moves (changes the
// status of) 10 or more tasks, or tasks in progress with a worker running.
// live(task) says whether one is. Returns {n, live, to} or null.
export var CONFIRM_AT = 10;
export function needsConfirm(entries, tasks, live) {
  var moving = entries.filter(function (e) { return "status" in e.after; });
  if (!moving.length) return null;
  var running = moving.filter(function (e) {
    var t = tasks[e.id];
    return t && e.before.status === "in_progress" && live(t);
  }).length;
  if (moving.length < CONFIRM_AT && !running) return null;
  return { n: moving.length, live: running, to: moving[0].after.status };
}

// ------------------------------------------------------------ sentences

export function count(n) { return n + (n === 1 ? " task" : " tasks"); }

// "Move 12 tasks to Backlog? 3 have a worker running."
export function confirmText(c, laneLabel) {
  var s = "Move " + count(c.n) + " to " + (laneLabel[c.to] || c.to) + "?";
  if (c.live) s += " " + c.live + (c.live === 1 ? " has" : " have") + " a worker running.";
  return s;
}

// What a batch did, for `who` (a title for one task, "4 tasks" for more):
// "Moved 4 tasks to Review", "Changed priority of 4 tasks to P0", ...
// What the batch changed, for the sentence: each field's value, or null
// when the tasks got different ones; labels: the union.
export function summary(entries) {
  var c = {};
  entries.forEach(function (e) {
    Object.keys(e.changes).forEach(function (k) {
      if (k === "labels_add" || k === "labels_remove") {
        c[k] = (c[k] || []).concat(e.changes[k].filter(function (n) { return (c[k] || []).indexOf(n) < 0; }));
      } else if (!(k in c)) c[k] = e.changes[k];
      else if (c[k] !== e.changes[k]) c[k] = null;
    });
  });
  return c;
}

// A value of null means the tasks got different values (an undo of tasks
// that had different priorities): "Changed priority of 4 tasks back".
// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline; bulk-write.js imports it (node tests load this alone).
export function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

export function phrase(changes, who, laneLabel, back) {
  var b = back ? " back" : "", out = [];
  function to(v, text, theirs) { return v === null ? (theirs ? " to their " + theirs : "") : " to " + text; }
  if ("status" in changes) out.push("moved " + who + b + to(changes.status, laneLabel[changes.status] || changes.status, "lanes"));
  if ("priority" in changes) out.push("changed priority of " + who + b + to(changes.priority, changes.priority));
  if ("owner" in changes) out.push("assigned " + who + b + to(changes.owner, changes.owner, "owners"));
  if ("sprint" in changes) {
    var sp = changes.sprint;
    out.push(sp === null ? "moved " + who + b + " to their sprints" : sp ? "moved " + who + b + " to " + (/^sprint\b/i.test(sprintText(sp)) ? sprintText(sp) : "sprint " + sprintText(sp)) : "took " + who + " out of their sprint");
  }
  // Model and size (task-model.js): "" routes by the rules / clears the size.
  if ("model" in changes) out.push(changes.model === null ? "set the model of " + who + b + " to their own" : changes.model ? "set the model of " + who + b + " to " + changes.model : "routed " + who + b + " by the rules");
  if ("size" in changes) out.push(changes.size === null ? "set the size of " + who + b + " to their own" : changes.size ? "set the size of " + who + b + " to " + changes.size : "cleared the size of " + who + b);
  (changes.labels_add || []).forEach(function (n) { out.push("added label " + n + " to " + who); });
  (changes.labels_remove || []).forEach(function (n) { out.push("removed label " + n + " from " + who); });
  var s = out.join("; ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// "; 1 refused: Fix login: a task can have at most 8 labels" (at most 3 named).
export function refusedText(refused) {
  if (!refused.length) return "";
  var named = refused.slice(0, 3).map(function (r) { return r.title + ": " + r.error; });
  var more = refused.length > 3 ? "; and " + (refused.length - 3) + " more" : "";
  return refused.length + " refused: " + named.join("; ") + more;
}

// "N selected", and the sentence the announcer says for it.
export function selectedText(n) { return n + " selected"; }
