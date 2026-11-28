// PM local board: which events get their own Activity feed row. Each kind
// here keeps its sentence (and its board refetch); eventKind(k, { feed })
// returns false for the events that would repeat a row next to them, so
// feed.js (inFeed) leaves just those out. The task sheet still lists a
// task's own events, and `pm log` has all of them.
//   - relation_add / relation_remove: logged on both tasks of a link; the
//     feed keeps one: the duplicate's side, or for "related" the side with
//     the smaller slug (so older events pair up too);
//   - request_update / request_message: one row per meaningful step (asked,
//     the assistant asked you, filed tasks or answered or left notes, failed,
//     the PM replied, closed or reopened; a goal handed to the PM to plan,
//     then planned as a sprint), not the run bookkeeping (status
//     working, pid, session, cost), the reply field next to the PM's own
//     message, the "result" message next to its status change, or your
//     answers (the assistant's next step is the row);
//   - run_transcript: told by the run_start / run_finish next to it;
//   - squad: a lead's pid/session/running/stopped bookkeeping, told by its
//     squad_launch / squad_resume / squad_exit / squad_stop;
//   - project: a settings save that changed nothing;
//   - update / status: a board edit's own write (via: "board_edit"), told
//     by the board_edit row logged with it (like the Inbox's _board_caused);
//   - task_add: a task a triage accept made (via: "triage_accept"), told by
//     its triage_accept row;
//   - comment_add: the item's text a triage duplicate copied onto the task
//     (via: "triage_duplicate"), told by its triage_duplicate row;
//   - push: the auto-push after a merge, told by the merge row (a failed
//     push, push_failed, and "Auto-push resumed" still show);
//   - gc: `pm gc --apply` clearing the worktrees and branches of merged
//     tasks, housekeeping after the merge rows (nothing to act on).
// What always shows: a merged task, a status change, a comment, a failed
// run, a sprint close; bookkeeping twins of those don't.
import { eventKind, feature } from "/core.js";

function slugOf(ev) {
  var pre = ev.project + "--", s = String(ev.task_id || "");
  return s.indexOf(pre) === 0 ? s.slice(pre.length) : s;
}

export function firstOfPair(d, ev) {
  if (d.kind === "duplicate") return d.role !== "original";
  return !d.other || slugOf(ev) < String(d.other);
}

function tasks(k) { return k + " task" + (k === 1 ? "" : "s"); }

function closedText(r, status, k) {
  return ["Request " + r + " closed" + (!status || status === "declined" ? "" : " as " + status) +
          (k > 0 ? ", " + tasks(k) + " linked" : "")];
}

// A request_update's feed sentence, or null when it gets no row.
export function requestUpdateText(d) {
  var c = d.changes && typeof d.changes === "object" ? d.changes : {};
  var st = c.status, r = d.request, t = c.task_slugs;
  var k = t ? ((t["new"] || []).length - (t.old || []).length) : 0;
  // A goal withdrawn before the PM said anything (request_goal.withdraw):
  // the Undo message's row says it.
  if (d.withdrawn) return null;
  // pm request close --sprint: a goal planned into a sprint (the sprint's
  // name as sprint-label.js says it, inline: node tests load this alone).
  if (d.via === "close" && d.sprint) {
    var s = String(d.sprint), n = (d.tasks || []).length;
    return ["Request " + r + " planned as " + (/^\s*sprint\b/i.test(s) ? s : "sprint " + s) + (n ? ": " + tasks(n) : "")];
  }
  // A goal result (request_goal.py): handed to the PM to plan.
  if (d.via === "result" && d.goal) return ["Request " + r + " handed to the PM to plan as a sprint"];
  // pm request close (via: "close"): always its row, even when the status
  // stayed the same (status: the one it closed as).
  if (d.via === "close") return closedText(r, d.status || (st && st["new"]), k);
  if (st && st.old === "working") {
    if (c.pid) return null; // a failed run: its "failed" message is the row
    if (k > 0) return ["The PM assistant filed " + tasks(k) + " for request " + r];
    if (st["new"] === "answered") return ["The PM assistant answered request " + r];
    return ["The PM assistant left notes for the PM on request " + r];
  }
  // pm request result with no assistant working on it (--no-assistant):
  // nobody closed it, a result was filed.
  if (d.via === "result") return ["Result filed for request " + r + (k > 0 ? ": " + tasks(k) : "")];
  if (st && st["new"] !== "working") {
    if (st["new"] === "new") return ["Request " + r + " reopened"];
    return closedText(r, st["new"], k);
  }
  if (!st && k > 0) return [tasks(k) + " linked to request " + r];
  return null;
}

// "questions", "result", "failed", "answers", "undo", "withdraw" (an Undo
// that withdrew a goal: its data has "withdrawn", which request_goal.withdraw
// writes right after "kind" so the preview keeps it) or "" (a plain message).
export function requestMessageKind(d) {
  var p = String(d.preview || ""), k = (p.match(/"kind": "(\w+)"/) || [])[1] || "";
  return k === "undo" && p.indexOf('"withdrawn": "') >= 0 ? "withdraw" : k;
}

var LEAD = { lead_pid: 1, lead_session: 1, status: 1 };
export function squadFeedRow(d) {
  var c = d.changes && typeof d.changes === "object" ? d.changes : null;
  if (d.action !== "update" || !c) return true;
  var keys = Object.keys(c);
  if (!keys.length || keys.some(function (k) { return !LEAD[k]; })) return true;
  var st = c.status || {};
  return !(c.lead_pid || (st.old === "running" && st["new"] === "stopped"));
}

export function projectFeedRow(d) {
  return !(d.action === "update" && d.changes && !Object.keys(d.changes).length);
}

eventKind("relation_add", { feed: firstOfPair });
eventKind("relation_remove", { feed: firstOfPair });
eventKind("request_update", { feed: function (d) { return !!requestUpdateText(d); } });
// pm request close on a waiting request also writes a PM message ("Closed as
// planned.", via: "close"): its request_update row says it already.
eventKind("request_message", { feed: function (d) {
  return d.via !== "close" && !/^(result|answers)$/.test(requestMessageKind(d));
} });
eventKind("run_transcript", { feed: function () { return false; } });
eventKind("squad", { feed: squadFeedRow });
eventKind("project", { feed: projectFeedRow });
// A board edit logs update/status (via: "board_edit"), then its board_edit.
export function notBoardEditTwin(d) { return d.via !== "board_edit"; }
eventKind("update", { feed: notBoardEditTwin });
eventKind("status", { feed: notBoardEditTwin });
eventKind("task_add", { feed: function (d) { return d.via !== "triage_accept"; } });
eventKind("comment_add", { feed: function (d) { return d.via !== "triage_duplicate"; } });
eventKind("push", { feed: function () { return false; } });
eventKind("gc", { feed: function () { return false; } });

feature({ name: "feed-rows", order: 410 });
