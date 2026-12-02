// PM local board: the data behind a squad's message thread (squad-thread.js
// draws it, squad-thread-entry.js puts its counts where you look). Every
// call goes through the board API of docs/squad-messages.md, section 7:
//   - the thread (GET /api/squads/<p>/<name>/messages) with its delivery
//     (GET .../delivery: when each reader last read it, and the lead's
//     process as the Squads view sees it);
//   - every squad in brief (GET /api/squad-messages/<p>): your unread
//     counts and the lead's open questions;
//   - writes as you: a message, answers, a read mark.
// And the words for delivery, in the request wait lines' pattern
// (request-wait.js): "Waiting for the lead for 4 min", "The lead last
// checked 2 min ago", and whether the lead is running, stopped (it is
// woken), or can't be reached.
import { api, enc, squadRow } from "/core.js";
import { span } from "/request-wait.js";

// The brief of every squad's thread for one project: {project, by: {name: row}}.
export var brief = { project: null, by: {}, questions: [] };

function base(project, name) { return "/api/squads/" + enc(project) + "/" + enc(name); }

// Your read marks this page saved, {"<project>/<name>": message id}. The
// brief is fetched on every squad_message event, so its answer can be
// computed before a read mark this page posts at the same moment (a lead's
// reply read in the open thread); a mark logs no event, so nothing would
// fetch it again. A row whose newest message is at or below the mark is
// read, whatever an older answer says (qa-bug-squad-card-unread-stays-
// after-reading). The server keeps one mark per reader: this is yours
// only; the PM's and the lead's counts are left as the server says.
var marks = {}, readers = [];
function mk(project, name) { return project + "/" + name; }

export function loadBrief(project) {
  return api("GET", "/api/squad-messages/" + enc(project)).then(function (d) {
    var by = {}, qs = [];
    (d.squads || []).forEach(function (r) {
      var m = marks[mk(project, r.squad)];
      if (m && r.last_id <= m && r.unread && r.unread.you) r.unread = Object.assign({}, r.unread, { you: 0 });
      by[r.squad] = r;
      if (r.question) qs.push({ squad: r.squad, question: r.question });
    });
    qs.sort(function (a, b) { return a.question.message - b.question.message; });
    brief.project = project;
    brief.by = by;
    brief.questions = qs;
    return brief;
  });
}

// {thread, delivery} for one squad; delivery is null if its route is missing.
export function loadThread(project, name) {
  return Promise.all([
    api("GET", base(project, name) + "/messages"),
    api("GET", base(project, name) + "/delivery").catch(function () { return null; })
  ]).then(function (r) { return { thread: r[0], delivery: r[1] }; });
}

export function say(project, name, body) {
  return api("POST", base(project, name) + "/messages", { body: body });
}

export function answer(project, name, answers) {
  return api("POST", base(project, name) + "/answers", { answers: answers });
}

// A read mark is a write as you (api() sends the page token). Once saved,
// the POST's thread is the squad's brief row and onRead() listeners hear
// it (squad-thread-entry.js fetches the brief again, after any answer
// already on its way).
export function markRead(project, name, upto) {
  var k = mk(project, name), was = marks[k];
  if (upto && !(was >= upto)) marks[k] = upto;
  return api("POST", base(project, name) + "/read", { upto: upto }).then(function (r) {
    var t = r && r.thread, row = brief.by[name];
    if (t && row && brief.project === project) {
      row.unread = t.unread;
      row.last_id = t.last_id;
      row.total = t.total;
      row.question = t.question;
    }
    readers.forEach(function (fn) { fn(project, name); });
    return r;
  }, function (x) {
    if (marks[k] === upto) marks[k] = was; // not saved: the server's count stands
    throw x;
  });
}

export function onRead(fn) { readers.push(fn); }

// Your unread count and open question for squad `name` (from the brief).
export function unreadFor(name) {
  var r = brief.by[name];
  return r ? (r.unread && r.unread.you) || 0 : 0;
}

export function questionFor(name) {
  var r = brief.by[name];
  return (r && r.question) || null;
}

// After you read a thread: its unread count is 0 at once, without a refetch.
export function readLocally(name, thread) {
  var r = brief.by[name];
  if (!r) return;
  r.unread = Object.assign({}, r.unread, { you: 0 });
  if (thread) r.question = thread.question;
}

// ------------------------------------------------------------ words

function ms(iso) { var t = Date.parse(iso || ""); return isNaN(t) ? null : t; }

function since(iso, now) {
  var t = ms(iso);
  if (t === null) return "";
  return now - t < 60000 ? "just now" : span(now - t) + " ago";
}

// The lead's state: the thread's own `lead` field when the lead's side
// gives one (docs/squad-messages.md 12.5: none, running, waking, stopped,
// unreachable), else the delivery route's, else the squad row's liveness
// (the Squads view's "Running"). `own`: the lead's side wakes a stopped
// lead when you write (squad_reach.kick()).
export function leadOf(d, name) {
  var t = d && d.thread, own = t && t.lead, del = d && d.delivery && d.delivery.lead;
  if (own && typeof own === "object") own = own.state;
  if (own) {
    // Just after a write woke it, the thread may still say "stopped"
    // until the detached wake takes the squad's claim: say "waking"
    // until a notice or another state shows the outcome.
    var w = woke[t.project + "/" + name];
    if (own === "stopped" && w && Date.now() - w.at < WAKE_MS && (t.notices || []).length === w.notes) own = "waking";
    return { state: own === "none" ? "idle" : own, own: true };
  }
  if (del && del.state) return { state: del.state, own: false };
  var row = squadRow(name);
  if (!row) return { state: "unknown", own: false };
  return { state: row.alive ? "running" : row.status === "idle" ? "idle" : "stopped", own: false };
}

var WAKE_MS = 90000, woke = {};
// The top line for a lead stopped by you, in the words of the line under a
// message sent to it ("Stored. The lead was stopped by you and stays stopped.").
export var HELD_HEAD = "The lead was stopped by you and stays stopped: your messages are stored; resume it to have it read them.";
// Why a wake failed for good (squad_reach.py notices()' cause).
var CAUSE = { folder_gone: "the folder its last run worked in is gone",
              folder_unknown: "pm has no record of the folder its last run worked in",
              folder: "its last run's folder can't be used",
              budget: "it stops at its budget cap before it reads them",
              max_turns: "it stops at its turn cap before it reads them" };

// A write you made: the POST's `lead` says what it did for the lead.
export function noteWrite(project, name, lead, thread) {
  var k = project + "/" + name;
  if (lead === "waking") woke[k] = { at: Date.now(), notes: ((thread && thread.notices) || []).length };
  else delete woke[k];
  if (thread && lead && thread.lead === "stopped" && lead === "waking") thread.lead = "waking";
}

// The newest failed wake's `retry` when a stuck launch claim refused it
// (launch_claim.py retry_text: what tries again), else null.
export function stuckRetry(t) {
  var failed = ((t && t.notices) || []).filter(function (n) { return n.kind === "wake_failed"; });
  var last = failed.length ? failed[failed.length - 1] : null;
  return last && last.cause === "stuck" && last.retry ? last.retry : null;
}

// What a write did for the lead, after "Sent to squad NAME" (the POST's
// `lead`, kick() in squad_reach.py; `thread`: the POST's thread).
export function writeWords(lead, name, thread) {
  var retry = lead === "unreachable" ? stuckRetry(thread) : null;
  return lead === "waking" ? ": its lead had stopped and is being woken up to read it"
    : lead === "running" ? ": its lead reads it between tasks"
    : lead === "none" ? ": its lead reads it when the squad is launched"
    : lead === "held" ? ": stored; the lead was stopped by you and stays stopped"
    : retry ? ", but its lead can't be reached: another start of this lead looks stuck; " + retry
    : lead === "unreachable" ? ", but its lead can't be reached: pm squad wake " + name + " tries again" : "";
}

// The lines at the top of a thread: {state, head, detail, wait, check, alert}.
export function deliveryTexts(d, name, now) {
  now = now === undefined ? Date.now() : now;
  var lead = leadOf(d, name), t = d.thread, out = { state: lead.state, head: "", detail: "", wait: "", check: "", alert: false };
  // Stopped by you (the thread's `held`): a message is stored and wakes
  // nobody until you resume it (squad_reach.py stopped_on_purpose()).
  if (lead.own && t.held && (lead.state === "stopped" || lead.state === "unreachable")) {
    out.state = "stopped";
    out.head = "Stopped";
    out.detail = HELD_HEAD;
  } else if (lead.state === "running") {
    out.head = "Running";
    out.detail = "The lead is running and reads new messages between tasks.";
  } else if (lead.state === "waking") {
    out.head = "Waking up";
    out.detail = "The lead had stopped and is being woken up to read your messages.";
  } else if (lead.state === "stopped") {
    out.head = "Stopped";
    out.detail = lead.own ? "The lead is stopped: your next message wakes it up to read the thread."
                          : "The lead is stopped: it reads your messages when it runs again (pm squad resume " + name + ").";
  } else if (lead.state === "idle") {
    out.head = "Not started";
    out.detail = "The lead hasn't been started: it reads your messages when the squad is launched (pm squad launch " + name + ").";
  } else if (lead.state === "unreachable") {
    out.head = "Can't be reached";
    out.alert = true;
    // Why is in the thread's notice, in its place; when another message
    // can't help (the lead's folder is gone), this line says so, from the
    // newest failed wake's cause.
    var failed = (t.notices || []).filter(function (n) { return n.kind === "wake_failed"; });
    var last = failed.length ? failed[failed.length - 1] : null;
    var cause = last ? last.cause : null, retry = stuckRetry(t);
    if (cause && !CAUSE[cause]) cause = null;
    // A stuck launch claim: what tries again is the server's (the notice's
    // last clause, launch_claim.py retry_text), never "your next message".
    out.detail = retry
      ? "The lead could not be woken, so nobody has read your messages yet: another start of this lead looks stuck. " +
        retry.charAt(0).toUpperCase() + retry.slice(1) + "."
      : cause ?"The lead could not be woken, so nobody has read your messages yet: " + CAUSE[cause] +
                         ". Another message won't wake it; the notice below says " +
                         (cause.indexOf("folder") === 0 ? "how to start a new lead." : "what to do.")
      : "The lead could not be woken, so nobody has read your messages yet. Your next message tries again, " +
        "or run pm squad wake " + name + ".";
  }
  var mark = (t.reads && t.reads.lead) || 0;
  var sent = t.messages.filter(function (m) { return m.author !== "lead"; });
  if (!sent.length) return out;
  var waiting = sent.filter(function (m) { return m.id > mark; });
  var at = d.delivery && d.delivery.read_at ? d.delivery.read_at.lead : null;
  if (waiting.length) {
    var start = ms(waiting[0].created);
    out.wait = start === null ? "Waiting for the lead" : "Waiting for the lead for " + span(now - start);
  } else {
    out.wait = "The lead has read every message";
  }
  if (at) out.check = "The lead last checked " + since(at, now);
  else if (!mark) out.check = "The lead hasn't checked the thread yet";
  return out;
}

// Under each message you or the PM wrote: whether the lead has read it.
export function receipt(m, t) {
  if (m.author === "lead") return null;
  var mark = (t.reads && t.reads.lead) || 0;
  return m.id <= mark ? { read: true, text: "Read by the lead" } : { read: false, text: "Not read by the lead yet" };
}

export var WHO = { you: "You", pm: "The PM", lead: "The lead" };
