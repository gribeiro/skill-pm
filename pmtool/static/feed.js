// PM local board: the Activity feed, and describeEvent(), the one place that
// turns an event into a sentence (the detail sheet's "Recent events" uses it
// too). The feed is a right rail at >= 1280 px and a drawer below that.
// Its first 50 events come from the one /api/events?limit=50 per project
// that the poll's cursor uses too (first-events.js); after that it only
// takes what core.js's poll hands to onEvents(). Quiet
// kinds (eventKind(k, { quiet: true })) never show: the server skips them
// (ui.quietKinds, from feed-quiet.js). A kind's feed(data, ev) returning
// false leaves that one event out of the feed only (one row per relation,
// no request bookkeeping rows); the task sheet still lists it.
import {
  $, ALL, LANE_LABEL, ago, el, eventKindSpec, feature, findTask, state, ui, when
} from "/core.js";
import { duration } from "/runs.js";

var LIMIT = 50;
var TITLE_MAX = 60, TEXT_MAX = 140;
var LONG = /^(notes|detail|goal|conventions|text|verdict)$/; // too long to quote

// ------------------------------------------------------------ sentences

function clip(s, n) {
  s = String(s).replace(/\s+/g, " ").trim();
  return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
}

// Any value as short text: never "null", "undefined", JSON or [object Object].
export function plain(v) {
  if (v === null || v === undefined || v === "") return "none";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.length ? clip(v.map(plain).join(", "), TEXT_MAX) : "none";
  if (typeof v === "object") {
    var keys = Object.keys(v);
    if (!keys.length) return "none";
    return clip(keys.map(function (k) { return k + " " + plain(v[k]); }).join(", "), TEXT_MAX);
  }
  return clip(v, TEXT_MAX);
}

function sha(s) { return s ? String(s).slice(0, 7) : ""; }
function lane(s) { return LANE_LABEL[s] ? LANE_LABEL[s].toLowerCase() : plain(s); }
function n(count, word) { return count + " " + word + (count === 1 ? "" : "s"); }
function len(v) { return Array.isArray(v) ? v.length : (typeof v === "number" ? v : 0); }

// "priority P1 → P0, notes edited" from {field: {old, new}} (or {field: value}).
export function changeList(changes) {
  if (!changes || typeof changes !== "object") return "";
  return Object.keys(changes).map(function (k) {
    var v = changes[k];
    var pair = v && typeof v === "object" && !Array.isArray(v) && "new" in v;
    if (LONG.test(k)) return k + " edited";
    if (k === "status") {
      return pair ? "status " + lane(v.old) + " → " + lane(v["new"]) : "status → " + lane(v);
    }
    // "Sprint 3 → Sprint 4", not "sprint Sprint 3 → Sprint 4" (names that
    // say "sprint" already; static/sprint-label.js has the same test).
    if (k === "sprint" && pair && /^sprint\b/i.test(String(v.old || v["new"] || ""))) {
      return (v.old ? plain(v.old) : "no sprint") + " → " + (v["new"] ? plain(v["new"]) : "no sprint");
    }
    return pair ? k + " " + plain(v.old) + " → " + plain(v["new"]) : k + " → " + plain(v);
  }).join(", ");
}

function testsText(t) {
  if (!t || typeof t !== "object") return "";
  return t.returncode === 0 ? "tests passed" : "tests failed (exit " + plain(t.returncode) + ")";
}

function fallback(kind, d) {
  var keys = d && typeof d === "object" && !Array.isArray(d) ? Object.keys(d) : [];
  if (!keys.length) return [kind || "event"];
  return [(kind || "event") + ": " + keys.map(function (k) {
    return k + ": " + plain(d[k]);
  }).join("; ")];
}

// The sentence as parts: strings, and {title} where the task's title goes.
export function eventParts(ev, taskTitle) {
  var d = ev && ev.data && typeof ev.data === "object" ? ev.data : {};
  var kind = ev && ev.kind ? String(ev.kind) : "";
  var slug = ev && ev.task_id && ev.project && ev.task_id.indexOf(ev.project + "--") === 0
    ? ev.task_id.slice(ev.project.length + 2) : (ev && ev.task_id) || "";
  var T = { title: clip(taskTitle || d.title || slug || "a task", TITLE_MAX) };
  var x, parts, spec = eventKindSpec(kind);
  // A registered sentence can leave an event to the default below.
  parts = spec && spec.sentence ? spec.sentence(d, T, ev) : null;
  if (parts) return parts;
  switch (kind) {
    case "run_start":
      parts = ["Worker started run " + plain(d.run) + " on ", T];
      if (d.model) parts.push(" (" + plain(d.model) + ")");
      if (d.note) parts.push(": " + plain(d.note));
      return parts;
    case "run_finish":
      parts = ["Run " + plain(d.run) + " on ", T, " finished: " + plain(d.outcome)];
      if (d.verdict) parts.push(" — " + plain(d.verdict));
      if (typeof d.seconds === "number") parts.push(" (" + duration(d.seconds) + ")");
      return parts;
    case "merge":
      parts = ["Merged ", T, " into " + plain(d.into || d.base)];
      if (d.merge_sha) parts.push(" (" + sha(d.merge_sha) + ")");
      x = [testsText(d.tests)];
      if (len(d.warnings)) x.push(n(len(d.warnings), "warning"));
      x = x.filter(Boolean);
      if (x.length) parts.push(", " + x.join(", "));
      return parts;
    case "merge_batch":
      parts = ["Merged a batch of " + n(len(d.merged), "task") + " into " + plain(d.base)];
      if (d.head_after) parts.push(" (" + sha(d.head_after) + ")");
      if (len(d.dropped)) parts.push(", " + len(d.dropped) + " dropped");
      if (d.tests && typeof d.tests.runs === "number") parts.push(", " + n(d.tests.runs, "test run"));
      return parts;
    case "merge_prepare":
      return ["Merged " + plain(d.base) + " into ", T, "'s branch" +
              (d.sha ? " (" + sha(d.sha) + ")" : "")];
    case "push":
      return ["Pushed " + plain(d.branch) + (d.merge_sha ? " (" + sha(d.merge_sha) + ")" : "")];
    case "push_failed":
      parts = ["Push of " + plain(d.branch) + " to " + plain(d.remote) +
               " failed; auto-push is paused"];
      if (d.error) parts.push(": " + plain(d.error));
      return parts;
    case "push_resumed":
      return ["Auto-push resumed"];
    case "status":
      parts = ["Moved ", T, " " + lane(d.from) + " → " + lane(d.to)];
      x = changeList(d.changes);
      if (x) parts.push("; " + x);
      return parts;
    case "update":
      x = changeList(d.changes);
      return x ? ["Updated ", T, ": " + x] : ["Updated ", T];
    case "board_edit":
      // {field: {old, new}} since event-consistency; older events: {field: new}.
      x = changeList(d.changes && typeof d.changes === "object" ? d.changes : d.fields);
      parts = d.source === "local-board" ? ["You edited ", T, " on the board"]
        : ["Edited ", T, " (" + plain(d.source) + ")"];
      if (x) parts.push(": " + x);
      return parts;
    case "review":
      x = [d.merge_clean ? "clean" : n(len(d.conflicts), "conflict")];
      if (!d.test_cmd && d.tests_returncode === null) x.push("no tests");
      else x.push(testsText({ returncode: d.tests_returncode }) +
                  (d.test_target === "branch" ? " on the branch" : ""));
      if (len(d.out_of_scope)) x.push(n(len(d.out_of_scope), "file") + " out of scope");
      return ["Reviewed ", T, ": " + x.join(", ")];
    case "task_add":
      x = [plain(d.priority), "owner " + plain(d.owner)];
      if (d.sprint) x.push(plain(d.sprint));
      if (d.squad) x.push("squad " + plain(d.squad));
      return [d.source === "local-board" ? "You added " : "Added ", T,
              (d.source === "local-board" ? " on the board" : "") + " (" + x.join(", ") + ")"];
    case "task_delete":
      return ["Deleted ", T, d.status ? " (was " + lane(d.status) + ")" : ""];
    case "note":
      return ["Note on ", T, d.text ? ": " + plain(d.text) : ""];
    case "sprint_add":
      parts = [plain(d.sprint) + " added"];
      if (d.goal) parts.push(": " + plain(d.goal));
      if (d.backfill) parts.push(" (backfilled, " + n(len(d.tasks), "task") + ")");
      return parts;
    case "sprint_start":
      return [plain(d.sprint) + " started"];
    case "sprint_close":
      parts = [plain(d.sprint) + " closed: " + len(d.done) + " done"];
      if (len(d.carried)) parts.push(", " + len(d.carried) + " carried to " + plain(d.carried_to));
      if (len(d.blocked)) parts.push(", " + len(d.blocked) + " blocked");
      return parts;
    case "project":
      if (d.action === "create") return ["Project created"];
      x = changeList(d.changes);
      return ["Project settings changed" + (x ? ": " + x : "")];
    case "board_import":
      if (ev.task_id) return ["Imported ", T, " from the board"];
      return ["Imported the project from the board"];
    case "gc":
      return ["Cleaned up worktrees: " + len(d.removed) + " removed, " + len(d.kept) + " kept" +
              (len(d.branches_deleted) ? ", " + n(len(d.branches_deleted), "branch") + " deleted" : "")];
    case "squad":
      x = "Squad " + plain(d.name);
      if (d.action === "create") return [x + " created"];
      if (d.action === "remove") {
        return [x + " removed" + (len(d.unassigned) ? " (" + n(len(d.unassigned), "task") + " unassigned)" : "")];
      }
      x += " changed";
      return [x + (changeList(d.changes) ? ": " + changeList(d.changes) : "")];
    case "squad_launch": case "squad_resume": case "squad_exit": case "squad_stop":
      x = { squad_launch: "launched", squad_resume: "resumed",
            squad_exit: "exited", squad_stop: "stopped" }[kind];
      parts = ["Squad " + plain(d.squad) + " lead " + x];
      if (d.pid && (kind === "squad_launch" || kind === "squad_resume")) parts.push(" (pid " + d.pid + ")");
      if (d.result && typeof d.result === "object" && d.result.subtype) {
        parts.push(": " + plain(d.result.subtype) + (d.result.is_error ? ", with an error" : ""));
      }
      return parts;
    case "squad_integrate":
      parts = ["Integrated squad " + plain(d.squad) + " into " + plain(d.base)];
      if (d.merge_sha) parts.push(" (" + sha(d.merge_sha) + ")");
      x = [testsText(d.tests)];
      if (d.push && typeof d.push === "object") x.push(d.push.pushed ? "pushed" : "not pushed");
      x = x.filter(Boolean);
      if (x.length) parts.push(", " + x.join(", "));
      return parts;
    // v7 storage (docs/storage.md): comments, sprint updates, views,
    // favourites, prefs, inbox, models, requests.
    case "comment_add":
      return [({ you: "You", pm: "The PM", worker: "A worker" }[d.author] || "Someone") + " commented on ", T,
              d.preview ? ": " + clip(d.preview, TEXT_MAX) : ""];
    case "comment_edit": return ["Comment edited on ", T];
    case "comment_delete": return ["Comment deleted on ", T];
    // sprint-updates.js registers this kind's sentence; this is its fallback.
    case "sprint_update":
      return [plain(d.sprint) + " update: " +
              ({ "on-track": "On track", "at-risk": "At risk", "off-track": "Off track" }[d.health] || plain(d.health)) +
              (d.preview ? " (" + clip(d.preview, TEXT_MAX) + ")" : "")];
    case "sprint_update_delete": return [plain(d.sprint) + " update deleted"];
    case "view_add": return ["View " + plain(d.name) + " saved"];
    case "view_update":
      return ["View changed" + (changeList(d.changes) ? ": " + changeList(d.changes) : "")];
    case "view_delete": return ["View " + plain(d.name) + " deleted"];
    case "favourite_add":
      return d.kind === "task" ? ["Favourited ", T] : ["Favourited a view"];
    case "favourite_move": return ["Favourites reordered"];
    case "favourite_remove":
      return d.kind === "task" ? ["Unfavourited ", T] : ["Unfavourited a view"];
    case "pref_set": return ["Preference " + plain(d.key) + " set"];
    case "pref_unset": return ["Preference " + plain(d.key) + " cleared"];
    case "inbox_read": case "inbox_unread": case "inbox_snooze": case "inbox_clear":
      return ["Inbox item " + { inbox_read: "read", inbox_unread: "marked unread",
                                inbox_snooze: d.until ? "snoozed" : "unsnoozed",
                                inbox_clear: "reset" }[kind]];
    case "inbox_seen": return ["Inbox seen"];
    case "model_add": return ["Model " + plain(d.model) + " added"];
    case "model_update": return ["Model " + plain(d.model) + " changed"];
    case "model_key": return ["Model " + plain(d.model) + " key " + (d.has_key ? "set" : "removed")];
    case "model_delete": return ["Model " + plain(d.model) + " deleted"];
    case "request_add":
      return ["You asked the PM" + (d.preview ? ": " + clip(d.preview, TEXT_MAX) : "")];
    case "request_update":
      return ["Request " + plain(d.request) + " updated" +
              (d.changes && d.changes.status ? ": " + plain(d.changes.status["new"]) : "")];
    case "request_message": return ["New message on request " + plain(d.request)];
    case "request_delete": return ["Request " + plain(d.request) + " deleted"];
  }
  return fallback(kind, d);
}

// The event as one plain sentence. Parts (a feature's too) lose control and bidi controls (sprint-label.js).
export function bare(s) { return String(s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\n\r\u000b\u000c\u001c-\u001f\u0085\u2028\u2029]/g, " "); }
export function describeEvent(ev, taskTitle) {
  return eventParts(ev, taskTitle).map(function (p) { return bare(typeof p === "string" ? p : p.title); }).join("");
}

export function isAlert(ev) { return ev.kind === "push_failed"; }

// Parts into a node: the title in <b>.
export function sentence(cls, ev, taskTitle) {
  var span = el("span", cls);
  eventParts(ev, taskTitle).forEach(function (p) {
    span.append(typeof p === "string" ? document.createTextNode(bare(p)) : el("b", null, bare(p.title)));
  });
  return span;
}

// ------------------------------------------------------------ the feed

var aside = $("activity"), list = $("activity-list"), toggle = $("activity-toggle");
var items = [];        // newest first, at most LIMIT
var loadedFor = null;  // project the first page was fetched for
var rows = {};         // event id -> {sig, li}
var openTask = null;   // detail.js openDetail, set by bindFeed

// Whether `ev` gets a feed row: not a quiet kind, not under All projects of a
// project hidden from the board (projects-shown.js), and its kind's feed() says yes.
export function inFeed(ev) {
  var spec = eventKindSpec(ev.kind);
  if ((spec && spec.quiet) || (state.project === ALL && ui.projectHidden && ui.projectHidden(ev.project))) return false;
  return !(spec && spec.feed) || !!spec.feed(ev.data || {}, ev);
}

function merge(events) {
  var seen = {};
  items = events.concat(items).filter(function (ev) {
    if (seen[ev.id] || !inFeed(ev)) return false;
    seen[ev.id] = true;
    return true;
  }).sort(function (a, b) { return b.id - a.id; }).slice(0, LIMIT);
}

function load() {
  var p = state.project;
  loadedFor = p;
  items = [];
  rows = {};
  ui.firstEvents(p).then(function (data) {
    if (loadedFor !== p) return;
    merge((data && data.events) || []);
    renderFeed();
  }, function (err) {
    if (loadedFor !== p) return;
    loadedFor = null; // retry on the next render
    list.replaceChildren(el("li", "muted feed-empty", err.network ? err.message : "Couldn't load activity: " + err.message));
  });
}

// core.js hook (via app.js): the events of one poll; "" is global (routes/core.py GLOBAL_KINDS).
export function onEvents(events) {
  var mine = events.filter(function (ev) {
    return state.project === ALL || ev.project === state.project || ev.project === "";
  });
  if (!mine.length || loadedFor !== state.project) return;
  merge(mine);
  renderFeed();
}

function row(ev) {
  var t = ev.task_id ? findTask(ev.task_id) : null;
  var title = t ? t.title : null;
  var sig = (t ? "1" : "0") + "|" + (title || "");
  var cached = rows[ev.id];
  if (cached && cached.sig === sig) return cached.li;
  var li = el("li");
  var box = el(t ? "button" : "div", "feed-row");
  box.dataset.ev = String(ev.id);
  if (isAlert(ev)) {
    box.dataset.tone = "alert";
    box.append(el("span", "feed-flag", "Push failed"));
  }
  if (state.project === ALL && ev.project) box.append(el("span", "proj", ev.project));
  box.append(sentence("feed-text", ev, title));
  var tm = el("time", "feed-age");
  tm.dateTime = ev.ts || "";
  tm.dataset.ts = ev.ts || ""; // tickAgo() (reconcile.js)
  tm.title = when(ev.ts);
  box.append(tm);
  if (t) {
    box.type = "button";
    box.dataset.id = t.id;
    box.setAttribute("aria-haspopup", "dialog");
    box.addEventListener("click", function () { if (openTask) openTask(t.id, box); });
  }
  li.append(box);
  rows[ev.id] = { sig: sig, li: li };
  return li;
}

// Called with every board render (app.js) and on new events.
export function renderFeed() {
  var hide = state.view === "squads" || (state.ready && !state.projects.length);
  toggle.hidden = hide;
  aside.hidden = hide;
  if (hide) { setOpen(false, false); return; }
  if (!state.projects.length) return;
  if (loadedFor !== state.project) { load(); list.replaceChildren(el("li", "muted feed-empty", "Loading…")); return; }
  items = items.filter(inFeed); // a project hidden since they came
  if (!items.length) { list.replaceChildren(el("li", "muted feed-empty", "No events yet")); return; }
  var next = items.map(row);
  var keep = {};
  items.forEach(function (ev) { keep[ev.id] = rows[ev.id]; });
  rows = keep;
  next.forEach(function (li, i) {
    var ev = items[i];
    li.querySelector(".feed-age").textContent = ago(ev.ts);
  });
  var same = next.length === list.children.length &&
    next.every(function (li, i) { return list.children[i] === li; });
  if (!same) {
    var active = document.activeElement;
    var had = active && list.contains(active);
    list.replaceChildren.apply(list, next);
    if (had && active.isConnected) active.focus({ preventScroll: true });
  }
}

// ------------------------------------------------------------ the drawer

function setOpen(open, restore) {
  var was = aside.classList.contains("open");
  aside.classList.toggle("open", open);
  toggle.setAttribute("aria-expanded", open ? "true" : "false");
  if (open && !was) $("activity-close").focus();
  if (!open && was && restore) toggle.focus();
}

export function bindFeed(open) {
  openTask = open;
  toggle.addEventListener("click", function () {
    setOpen(!aside.classList.contains("open"), true);
  });
  $("activity-close").addEventListener("click", function () { setOpen(false, true); });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented || !aside.classList.contains("open")) return;
    if ($("detail").open) return; // Esc closes the sheet first
    e.preventDefault(); // one Escape, one thing: the drawer, then Filters (header-pin.js)
    setOpen(false, true);
  });
}

feature({ name: "feed", order: 60, bind: function () { bindFeed(ui.openDetail); },
          onEvents: onEvents, render: renderFeed });
