// PM local board: idle worker slots near the sprint strip. When worker slots
// are free while tasks are ready (pmtool/idle_slots.py: open runs against
// the project's max_workers; ready tasks of the active and planned sprints)
// the board says "5 of 6 worker slots free, 4 tasks ready (2 in the active
// sprint, 2 in planned sprints)." and, when the PM stated a hold (pm pm hold
// --reason), "The PM is holding them since 14:02 (until 14:32): <reason>".
// The hold never hides the free slots: both show. Nothing shows when all is
// well. With worker slots per model (pm project slots) a line per pool with
// free slots, the shared pool first: "1 of 3 shared worker slots free, ..."
// and "2 of 4 gpt-6.2-sol worker slots free, 3 tasks ready for it (...).",
// then each full pool tasks wait for ("gpt-6.2-sol: 4 of 4 worker slots in
// use; 1 task waits for it."). Inside the strip under the goal (after the
// sprint update's line) while the strip shows open, else on its own just
// after it (no sprint shown, or the phone's folded strip, which hides all
// but its head).
// Data: GET /api/projects/<p>/slots, again when an event may change it
// (runs, moves, sprints, holds) and every minute (a hold lapses by itself).
// Text is set with textContent only: the reason is the PM's words.
import { $, api, el, enc, eventKind, feature, state } from "/core.js";

var box = null, data = null, forProject = null, seq = 0, at = 0, sig = "", timer = null;
var KINDS = /^(run_start|run_finish|run_alive|status|task_add|task_delete|update|merge|project|sprint_[a-z_]+|slots_hold(_clear)?)$/;

function clock(iso) {
  var t = Date.parse(iso || "");
  return isNaN(t) ? "" : new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

eventKind("slots_hold", { board: false, sentence: function (d) {
  var who = d.by === "you" ? "You" : "The PM";
  return [who + " held free worker slots for " + plural(Number(d.minutes) || 0, "minute", "minutes") +
          (d.reason ? ": " + String(d.reason) : "")];
} });
eventKind("run_alive", { board: false, sentence: function (d) {
  var who = d.by === "you" ? "You" : "The PM";
  return [who + " saw run #" + (d.run || "?") + " alive, for " + plural(Number(d.minutes) || 0, "minute", "minutes") +
          (d.note ? ": " + String(d.note) : "")];
} });
eventKind("slots_hold_clear", { board: false, sentence: function (d) {
  return [(d.by === "you" ? "You" : "The PM") + " ended the hold on free worker slots"];
} });

// One pool's count line. `who` names the pool ("" with no per-model slots:
// the line as it always was; "shared " or "<model> "); `forIt` after "ready".
function countText(e, who, forIt) {
  var where = [];
  if (e.ready_here_count) where.push(e.ready_here_count + " in the active sprint");
  if (e.ready_in_planned_count) where.push(e.ready_in_planned_count + " in planned sprints");
  return e.free + " of " + e.max_workers + " " + who + (e.max_workers === 1 ? "worker slot" : "worker slots") +
         " free, " + plural(e.ready, "task", "tasks") + " ready" + forIt + (where.length ? " (" + where.join(", ") + ")" : "") + ".";
}

// Every pool, shared first (pmtool/model_slots.py): each entry, a hold's
// held_pools, and the full pools tasks wait for (said once).
function pools(d) {
  var flat = [], full = [], seen = {};
  (d.pools || []).forEach(function (e) {
    [e].concat(e.held_pools || []).forEach(function (x) { flat.push(x); });
    (e.full_pools || []).forEach(function (f) {
      if (!seen[f.model]) { seen[f.model] = 1; full.push(f); }
    });
  });
  return { flat: flat, full: full };
}

// The lines for a payload: [] when all is well.
export function slotLines(d) {
  var e = d && d.idle_slots, out = [];
  if (!e) return out;
  var ps = d.pools && d.pools.length ? pools(d) : { flat: [e], full: [] };
  ps.flat.forEach(function (p) {
    var named = "model" in p;
    out.push({ cls: "idle-slots-count", text: countText(p, !named ? "" : p.model == null ? "shared " : p.model + " ",
                                                         named && p.model != null ? " for it" : "") });
  });
  ps.full.forEach(function (f) {
    out.push({ cls: "idle-slots-full", text: f.model + ": " + f.running + " of " +
               plural(f.slots, "worker slot", "worker slots") + " in use; " + plural(f.waiting, "task waits", "tasks wait") + " for it." });
  });
  var h = e.hold || (d && d.hold);
  if (h) {
    out.push({ cls: "idle-slots-hold", text: (h.by === "you" ? "You are holding them" : "The PM is holding them") +
               " since " + clock(h.since) + " (until " + clock(h.until) + "): " + String(h.reason || "no reason given") });
  }
  ps.flat.reduce(function (a, p) { return a.concat(p.stale_runs || []); }, []).forEach(function (r) {
    out.push({ cls: "idle-slots-stale", text: "The run on " + r.slug + " has been open " + r.hours + " h" +
               (r.seen_alive_until ? "; the PM saw it alive (until " + clock(r.seen_alive_until) + ")."
                                   : " with no live worker: pm recover checks it.") });
  });
  return out;
}

var watched = null;

function build() {
  box = el("div", "idle-slots");
  box.id = "idle-slots";
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Worker slots");
  box.hidden = true;
}

function place() {
  var strip = $("sprint-strip");
  if (!strip) return;
  var inside = !strip.hidden && !strip.classList.contains("compact");
  var after = inside ? ($("sprint-update") && !$("sprint-update").hidden ? $("sprint-update") : $("sprint-goal")) : strip;
  if (!after) return;
  if (after.nextElementSibling !== box) after.after(box);
  box.classList.toggle("is-alone", !inside);
}

function paint() {
  if (!box) return;
  var show = state.view === "board" && !!state.project && data && data.project === state.project;
  var lines = show ? slotLines(data) : [];
  box.hidden = !lines.length;
  if (!lines.length) { sig = ""; return; }
  place();
  var s = lines.map(function (l) { return l.cls + "\n" + l.text; }).join("\n\n");
  if (s === sig) return;
  sig = s;
  box.replaceChildren.apply(box, lines.map(function (l) { return el("p", l.cls, l.text); }));
}

function load() {
  var project = state.project, n = ++seq;
  forProject = project;
  at = Date.now();
  if (!project) { data = null; paint(); return; }
  api("GET", "/api/projects/" + enc(project) + "/slots").then(function (d) {
    if (n !== seq || project !== state.project) return;
    data = d;
    paint();
  }, function () { /* keeps what it showed; the next event or minute retries */ });
}

function soon() {
  if (timer) return;
  timer = setTimeout(function () { timer = null; load(); }, 400);
}

function render() {
  if (!box) build();
  var strip = $("sprint-strip");
  if (strip && watched !== strip && window.MutationObserver) {
    // The phone folds and unfolds the strip without a render.
    watched = strip;
    new MutationObserver(function () { if (!box.hidden) place(); })
      .observe(strip, { attributes: true, attributeFilter: ["class", "hidden"] });
  }
  if (forProject !== state.project || Date.now() - at > 60000) load();
  paint();
}

function onEvents(events) {
  if ((events || []).some(function (e) { return e && KINDS.test(e.kind || ""); })) soon();
}

setInterval(function () { if (!document.hidden && box) render(); }, 60000);

feature({ name: "idle-slots", order: 335, render: render, onEvents: onEvents });
