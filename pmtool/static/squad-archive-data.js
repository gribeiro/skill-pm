// PM local board: the data and the words behind archiving a squad on the
// board (squad-archive.js, squad-archive-confirm.js, squad-archive-page.js;
// the API is pmtool/routes/squad_archive.py, README_AGENTS.md "Archiving a
// squad", docs/squad-messages.md section 13):
//   - which squads are archived: state.squadArchived (poll.js, the names
//     /api/squads left out) and their rows (archived_at, goal, counts) from
//     /api/squads?archived=1, fetched when those names change;
//   - "Show archived" on the Squads page: a per-browser choice (prefs.js
//     readLocal/writeLocal), kept across reloads;
//   - the guard, archive and restore calls;
//   - plain sentences for the guard's open items, a scope conflict and an
//     overlap after a restore.
import { ALL, api, enc, errorText, feature, findTask, refresh, state } from "/core.js";
import { announce } from "/keys.js";
import { readLocal, writeLocal } from "/prefs.js";
import { say } from "/undo.js";

var SHOW_KEY = "pm-squads-show-archived";
var rows = { key: null, list: [], loading: null };
var listeners = [];

// ------------------------------------------------------------ which

export function archivedNames() {
  return state.project !== ALL && state.squadsFor === state.project ? (state.squadArchived || []) : [];
}

export function isArchived(name) { return archivedNames().indexOf(name) >= 0; }

// The archived squads' rows ([] until fetched); onRows(fn) hears a fetch.
export function archivedRows() {
  var names = archivedNames();
  return rows.key === rowsKey() ? rows.list.filter(function (r) { return names.indexOf(r.name) >= 0; }) : [];
}
export function archivedRow(name) { return archivedRows().filter(function (r) { return r.name === name; })[0] || null; }
export function onRows(fn) { listeners.push(fn); }

function rowsKey() { return state.project + "\n" + archivedNames().join("\n"); }

// Fetch the rows when the archived names changed (or `force`).
export function loadRows(force) {
  var names = archivedNames(), key = rowsKey(), p = state.project;
  if (!names.length || (!force && (rows.key === key || rows.loading === key))) return;
  rows.loading = key;
  api("GET", "/api/squads?project=" + enc(p) + "&archived=1").then(function (d) {
    if (rows.loading !== key) return;
    rows.loading = null;
    if (p !== state.project) return;
    rows.key = rowsKey();
    rows.list = ((d && d.squads) || []).filter(function (r) { return r.archived; });
    listeners.forEach(function (fn) { fn(); });
  }, function () { if (rows.loading === key) rows.loading = null; });
}

// ------------------------------------------------------------ the toggle

export function showArchived() { return readLocal(SHOW_KEY) === true; }
export function setShowArchived(on) { writeLocal(SHOW_KEY, on ? true : null); }

// ------------------------------------------------------------ calls

function base(name) { return "/api/squads/" + enc(state.project) + "/" + enc(name); }
export function guard(name) { return api("GET", base(name) + "/archive"); }
export function archive(name, confirm) { return api("POST", base(name) + "/archive", confirm ? { confirm: true } : {}); }
export function restore(name) { return api("POST", base(name) + "/restore", {}); }

// ------------------------------------------------------------ words

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

function taskName(slug) {
  var t = findTask(state.project + "--" + slug) ||
    state.tasks.filter(function (x) { return x.slug === slug && x.project === state.project; })[0];
  return t && t.title ? t.title : slug;
}

// One guard item ({kind, text, ...}) as a sentence for the confirm.
export function itemText(i) {
  if (i.kind === "lead_running") return "Its lead is running. It will be stopped first.";
  if (i.kind === "lead_unknown") return "pm couldn't check whether its lead is running, so it can't be archived yet. Try again in a moment.";
  if (i.kind === "tasks") {
    var ts = i.tasks || [];
    return plural(ts.length, "task is", "tasks are") + " still in progress or in review: " + ts.map(function (t) {
      return taskName(t.slug) + " (" + String(t.status || "").replace("_", " ") + ")";
    }).join(", ") + ". They stay as they are.";
  }
  if (i.kind === "unmerged") return plural(i.commits, "commit", "commits") + " on " + i.branch + " " + (i.commits === 1 ? "is" : "are") + " not in " + i.base + " yet.";
  if (i.kind === "branch_unchecked") return "pm could not check " + (i.branch || "its branch") + " for unmerged commits.";
  if (i.kind === "unread") return plural(i.messages, "message", "messages") + " from its lead you haven't read.";
  if (i.kind === "question") return "Its lead asked you a question that is still open.";
  return i.text || i.kind;
}

// What the confirming button says for these open items.
export function confirmLabel(items) {
  if (items.some(function (i) { return i.kind === "lead_running"; })) return "Stop the lead and archive";
  return items.some(function (i) { return i.kind !== "branch_unchecked"; }) ? "Archive anyway" : "Archive";
}

export var WHAT_IT_DOES = "It leaves the Squads list and filters. Its tasks, runs and thread stay readable. You can restore it.";

// The guard's `refused` ({reason, message}) as a sentence.
export function refusedText(name, r) {
  if (r.reason === "qa") return "Squad " + name + " is this project's QA squad and QA is on, so it can't be archived. Turn QA off first in Settings, QA (or pm project set --no-qa).";
  if (r.reason === "archived") return "Squad " + name + " is already archived.";
  var m = String(r.message || "");
  return m.charAt(0).toUpperCase() + m.slice(1) + ".";
}

// A 409 scope refusal's conflicts as sentences, and what to do.
export function conflictText(name, conflicts) {
  var bits = (conflicts || []).map(function (c) {
    return c.glob === c.theirs ? "squad " + c.squad + " now owns " + c.glob
      : c.glob + " and " + c.theirs + " of squad " + c.squad + " both claim " + c.path;
  });
  var who = (conflicts || []).map(function (c) { return c.squad; }).filter(function (s, i, a) { return a.indexOf(s) === i; });
  return "Squad " + name + " can't be restored: " + bits.join("; ") + ". Change one of the scopes first (pm squad update " +
    (who[0] || "NAME") + " --scope GLOB, or pm squad update " + name + " --scope GLOB), then restore it.";
}

// A restore's overlaps (globs shared with another squad) as one note.
export function overlapText(overlaps) {
  if (!overlaps || !overlaps.length) return "";
  return "Shares paths with " + overlaps.map(function (o) {
    return "squad " + o.squad + " (" + o.glob + " and " + o.theirs + ")";
  }).join(", ") + ": the longest match owns each path.";
}

// ------------------------------------------------------------ restore

// Restore squad `name`: {ok, note} (the overlap note) or {ok: false, text,
// reason}. It says how it went (the toast and the announcer when `toast`,
// else the announcer only: the caller shows the refusal in place).
export function restoreSquad(name, toast) {
  return restore(name).then(function (res) {
    var note = overlapText(res && res.overlaps);
    say("Restored squad " + name + "." + (note ? " " + note : ""));
    return refresh().then(function () { return { ok: true, note: note }; }, function () { return { ok: true, note: note }; });
  }, function (x) {
    var b = (x && x.body) || {};
    var text = b.reason === "scope" ? conflictText(name, b.conflicts)
      : b.reason === "not_archived" ? "Squad " + name + " isn't archived any more."
      : errorText("Couldn't restore squad " + name + ": ", x);
    if (b.reason === "not_archived") refresh();
    if (toast) say(text); else announce(text);
    return { ok: false, text: text, reason: b.reason || null };
  });
}

feature({ name: "squad-archive-data", order: 833 });
