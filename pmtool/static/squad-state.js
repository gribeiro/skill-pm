// PM local board: a squad lead's state in words (docs/design/squads.md
// section 4; README_AGENTS.md "The lead's state"). The server decides the
// state (`lead.state` of each /api/squads row, pmtool/squad_state.py); the
// lead's open question comes from squad-thread-data.js questionFor() and
// is passed in here, never fetched. This module only turns a row into the
// word, its tone, since when, one sentence, the one action and whether
// Stop shows: pure functions over one table, no DOM, no fetch, no imports,
// so node can run it (tests/test_squads_list_rows.py) and the squad's page
// can use the same words (squad-page-head.js: the badge, the action group
// and the lead panel with its facts line).
//
// A sentence is a list of parts: a string, {task: {slug, title}} (a task
// link), {quote: text} (the lead's question) or {code: text}.

// key: [word, tone, rule, since, action]. tone: the badge's data-tone;
// rule: the row's 3 px rule when it asks you to act; since: "for" (it has
// lasted that long) or "ago"; action: the state's one action, or "".
var TABLE = {
  waiting:     ["Waiting for you",     "you",      "you",    "for", "answer"],
  ended_early: ["Ended early",         "danger",   "danger", "ago", "resume"],
  max_turns:   ["Hit its turn limit",  "danger",   "danger", "ago", "resume"],
  budget:      ["Hit its budget",      "danger",   "danger", "ago", "resume"],
  error:       ["Stopped by an error", "danger",   "danger", "ago", "resume"],
  unreachable: ["Can't be woken",      "danger",   "danger", "ago", "see"],
  has_work:    ["Has work again",      "amber",    "amber",  "ago", "resume"],
  starting:    ["Starting",            "progress", "",       "",    ""],
  stopping:    ["Stopping",            "progress", "",       "",    ""],
  waking:      ["Waking up",           "progress", "",       "",    ""],
  running:     ["Running",             "accent",   "",       "for", ""],
  unknown:     ["Can't check now",     "neutral",  "",       "for", ""],
  not_started: ["Not started",         "neutral",  "",       "",    "start"],
  stopped:     ["Stopped",             "neutral",  "",       "ago", ""],
  archived:    ["Archived",            "neutral",  "",       "ago", "restore"]
};

// The state's one action: its label, the label while it runs, whether it
// is the primary button, and the route it posts to (none: it opens something).
export var ACTIONS = {
  answer:  { label: "Answer",  primary: true },
  resume:  { label: "Resume",  busy: "Resuming…", primary: true, post: "resume" },
  start:   { label: "Start",   busy: "Starting…", primary: false, post: "start" },
  see:     { label: "See why", primary: false },
  restore: { label: "Restore", primary: false }
};

// What each state does not offer, and why (the note's 4.1 table; shown
// nowhere, kept here so the rule is written once and tests can read it).
export var NOT_OFFERED = {
  waiting: "Resume: answering wakes the lead with the answer",
  unreachable: "Resume: when the folder is the cause it can't help",
  starting: "anything that changes the lead", stopping: "anything that changes the lead",
  waking: "anything that changes the lead",
  running: "Resume, Start: it runs",
  unknown: "Stop, Resume, Start: each would act on a guess",
  not_started: "Resume: there is no session",
  stopped: "Resume, Start: with nothing ready it would spend money and stop again" +
           " (Resume is offered when you stopped it: it reads your stored messages)"
};

export var STATES = Object.keys(TABLE);
export var PROBLEMS = ["ended_early", "max_turns", "budget", "error"];

export function word(key) { return (TABLE[key] || [key])[0]; }

// ------------------------------------------------------------ small words

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

// "A", "A and B", "A, B and C" over parts (strings or task parts).
function listOf(items, more) {
  var out = [];
  items.forEach(function (it, i) {
    if (i) out.push(i === items.length - 1 && !more ? " and " : ", ");
    out.push(it);
  });
  if (more) out.push(" and " + more + " more");
  return out;
}

function tasks(list, total) {
  var items = (list || []).map(function (t) { return { task: { slug: t.slug, title: t.title || t.slug } }; });
  var more = Math.max(0, (total || 0) - items.length);
  return listOf(items, items.length ? more : 0);
}

export function parseTime(iso) {
  if (!iso) return null;
  var s = String(iso);
  if (/^\d{4}-\d\d-\d\d \d/.test(s)) s = s.replace(" ", "T");
  if (/T\d\d:\d\d(:\d\d(\.\d+)?)?$/.test(s)) s += "Z";
  var t = Date.parse(s);
  return isNaN(t) ? null : t;
}

// A span in the note's words: "1 min", "25 min", "2 h", "2 days".
export function span(ms) {
  if (ms < 60000) return "less than a minute";
  var m = Math.round(ms / 60000);
  if (m < 60) return m + " min";
  var h = Math.round(m / 60);
  if (h < 48) return h + " h";
  return Math.round(h / 24) + " days";
}

// "for 2 h", "40 min ago", "just now", or "".
export function sinceText(iso, kind, now) {
  var t = parseTime(iso);
  if (t === null || !kind) return "";
  var d = Math.max(0, now - t);
  if (kind === "for") return "for " + span(d);
  return d < 60000 ? "just now" : span(d) + " ago";
}

// "Last active 2 h ago" words: "just now" or "2 h ago".
export function agoText(iso, now) {
  var t = parseTime(iso);
  if (t === null) return "";
  var d = Math.max(0, now - t);
  return d < 60000 ? "just now" : span(d) + " ago";
}

// "$251" from $10, "$4.10" under $10 (the note's section 6); "" for none.
export function money(v) {
  if (v === null || v === undefined || isNaN(v)) return "";
  v = Number(v);
  return "$" + (v < 10 ? v.toFixed(2) : Math.round(v).toLocaleString("en"));
}

function budgetWords(c, spend) {
  var b = c && c.budget !== undefined && c.budget !== null ? c.budget : spend && spend.budget;
  return b === null || b === undefined ? "" : money(b);
}

// ------------------------------------------------------------ the sentence

function left(row) {
  var s = row.sprint || {};
  return (s.ready || 0) + (s.in_progress || 0);
}

function questionWords(q) {
  var qs = (q && q.questions) || [];
  var words = qs.map(function (x) { return (x && (x.question || x.header)) || ""; }).filter(Boolean);
  return words.join(" ") || "a question";
}

export function sentence(key, row, question, word0, now) {
  var s = row.sprint || {}, run = row.running || [], ready = row.ready_titles || [];
  var c = row.lead_controls || {}, n = left(row), lead = row.lead || {};
  if (now === undefined) now = Date.now();
  var where = s.name ? " of " + s.name : "";
  switch (key) {
    case "waiting":
      return ["The lead asks: ", { quote: questionWords(question) }, " Answering wakes it up."];
    case "ended_early":
      if (!run.length) return ["The lead stopped early with " + plural(n, "task", "tasks") + " left. Resume tells the lead to look for unsaved work and restart them."];
      return ["The lead stopped while " + plural(run.length, "task was", "tasks were") + " in progress: "]
        .concat(tasks(run), [". Their workers were probably cut off. Resume tells the lead to look for unsaved work and restart them."]);
    case "max_turns":
      // The stored cap (lead_controls.max_turns); without it, the old words.
      var cap = c.max_turns;
      if (cap) {
        return ["The lead stopped at its limit of " + cap.toLocaleString("en") + " turns with " + plural(n, "task", "tasks") +
                " left. Resume gives it another " + cap.toLocaleString("en") + "."];
      }
      return ["The lead stopped at its turn limit with " + plural(n, "task", "tasks") +
              " left. Resume gives it the same number of turns again."];
    case "budget":
      // A QA squad's Resume runs at the QA cap (lead_controls.cap.qa_cap),
      // whatever the last run had (a user's override at a terminal).
      var b = budgetWords(c, row.spend), qa = c.cap && c.cap.qa_cap;
      return ["The lead stopped at its " + (b ? b + " " : "") + "budget for one run, with " +
              plural(n, "task", "tasks") + " left. Resume starts a new run " +
              (qa ? "at the QA cap (" + money(qa) + ")." : "with the same budget.")];
    case "error":
      return ["The lead's last run ended with an error, with " + plural(n, "task", "tasks") + " left. ",
              { code: "pm squad logs " + row.name }, " shows why; Resume tries again."];
    case "unreachable":
      // The last failed wake's cause (row.wake_failed.why), as its notice says it.
      var why = row.wake_failed && row.wake_failed.why;
      if (why) {
        return ["Your messages are waiting, but the lead could not be woken: " + why.replace(/[.\s]+$/, "") +
                ". See why opens the thread at the notice that says what to do."];
      }
      return ["Your messages are waiting, but the lead could not be woken. See why opens the thread at the notice that says why."];
    case "has_work":
      var out = ["The lead is stopped and "], r = s.ready || ready.length;
      if (r) out = out.concat([plural(r, "task is", "tasks are") + " ready: "], tasks(ready, r));
      if (run.length) {
        if (r) out.push(", and ");
        out = out.concat([plural(run.length, "task was", "tasks were") + " left in progress: "], tasks(run),
                         ["; Resume tells the lead to look for unsaved work first."]);
      } else if (!r) out.push("has tasks left.");
      else out.push(".");
      return out;
    case "starting":
      return ["The lead is starting. It reads the goal, its tasks and your messages first."];
    case "stopping":
      return ["The lead and its workers are stopping."];
    case "waking":
      return ["The lead was stopped; it is being woken up to read your message."];
    case "running":
      return run.length ? ["Working on "].concat(tasks(run), ["."]) : ["Running, between tasks."];
    case "unknown":
      return ["The computer is too busy to tell whether the lead is running (last known: " +
              word(lead.was || "running").toLowerCase() + "). Nothing to do: this page checks again by itself."];
    case "not_started":
      var r2 = s.ready || ready.length;
      // Its type stops a start (lead_controls.type_refusal): Start is
      // disabled, and the line under the actions says what to run.
      var then = c.type_refusal && c.type_refusal.reason === "type_unknown"
        ? "Start is unavailable until the board can check its type."
        : c.type_refusal ? "Its type stops it from starting: the line under the actions says what to run in a terminal."
                                : "Start it when you want the squad to work.";
      if (!r2) return ["The lead has never run. " + then];
      return ["The lead has never run. " + plural(r2, "task is", "tasks are") + " ready: "]
        .concat(tasks(ready, r2), [". " + then]);
    case "stopped":
      var fin = s.finished ? agoText(s.finished, now) : "";
      var done = s.total && s.done === s.total ? "Finished its tasks" + where + (fin ? " " + fin : "") + ". " : "";
      // Stopped by you (row.held): a message is stored and wakes nobody.
      return [done + "Nothing to do: no task" + where + " is ready. " +
              (row.held ? "You stopped the lead, so a message is stored and doesn't wake it; Resume has it read your messages."
                        : "Writing to the squad wakes the lead.")];
    case "archived":
      return ["Its tasks, runs and thread stay readable. Its lead isn't started or woken until you restore it."];
  }
  return [word0 || String(key)];
}

// ------------------------------------------------------------ the view

// Everything a row shows of its lead, from the row and the question:
// {key, word, tone, live, rule, since, sentence, action, stop, cap}. The
// server's state stands while this page's own Resume runs (README_AGENTS.md
// "The lead's state": the button's "Resuming…" covers that second).
export function leadView(row, question, now) {
  now = now === undefined ? Date.now() : now;
  var lead = row.lead || {}, c = row.lead_controls || null;
  var key = lead.state === "archived" || (row.squad && row.squad.archived) ? "archived"
          : question ? "waiting" : lead.state;
  if (!TABLE[key]) key = "stopped";
  var t = TABLE[key];
  var since = key === "waiting" ? sinceText(question && question.created, "for", now)
                                : sinceText(lead.since, t[3], now);
  var kind = t[4];
  // Stopped by you (row.held): the thread's top line says "resume it to
  // have it read them", so the row offers Resume, not as the primary: with
  // nothing ready it isn't asked of you.
  if (key === "stopped" && row.held) kind = "resume";
  var act = kind ? Object.assign({ kind: kind }, ACTIONS[kind]) : null;
  if (act && key === "stopped") act.primary = false;
  if (act && act.post) {
    act.enabled = !c || (act.post === "start" ? !!c.can_start : !!c.can_resume);
    // Its type stops it (lead_controls.type_refusal): shown, disabled, with
    // the type's line under the actions as the reason (squad-type.js).
    act.refused = !!(c && c.type_refusal);
  }
  var transit = key === "starting" || key === "stopping" || key === "waking" || key === "unknown";
  var alive = (c ? c.liveness : row.liveness) === "alive";
  return {
    key: key, word: t[0], tone: t[1], live: key === "running", rule: t[2], since: since,
    sentence: sentence(key, row, question, t[0], now),
    action: act,
    stop: !transit && key !== "archived" && alive && (!c || !!c.can_stop),
    cap: (key === "budget" || key === "max_turns") && c && c.cap ? c.cap : null
  };
}

// The text of a sentence's parts (for aria and tests).
export function plain(parts) {
  return parts.map(function (p) {
    if (typeof p === "string") return p;
    if (p.task) return p.task.title;
    if (p.quote) return "\u201C" + p.quote + "\u201D";
    return p.code || "";
  }).join("");
}

// ------------------------------------------------------------ the squad's page

// The lead panel's "since" (the note's section 14): "waiting for 2 h",
// "running for 25 min", "stopped 40 min ago", "never run"; "" where the
// badge says it all (starting, stopping, waking up, archived).
export function panelSince(v) {
  var s = v.since;
  switch (v.key) {
    case "waiting": return "waiting" + (s ? " " + s : "");
    case "running": return "running" + (s ? " " + s : "");
    case "unknown": return s ? "not checked " + s : "";
    case "unreachable": return s ? "couldn't be woken " + s : "";
    case "not_started": return "never run";
    case "starting": case "stopping": case "waking": case "archived": return "";
  }
  return "stopped" + (s ? " " + s : "");
}

function cents(v) {
  return "$" + Number(v).toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function count(n, one, many) { return Number(n).toLocaleString("en") + " " + (n === 1 ? one : many); }

function capMoney(v) { v = Number(v); return v === Math.round(v) ? "$" + v.toLocaleString("en") : cents(v); }

// The lead panel's facts line (section 6), as [{text, title}]: "Last
// active 2 days ago", "$251.40 so far over 14 runs", "4,210 turns",
// "budget $30 a run" (while running: "this run $4.10 of its $20.00
// budget"), "2 commands refused" (the commands in its title). Nothing for
// a lead that never ran: the panel's "never run" says it.
export function facts(row, key, now) {
  var out = [], sp = row.spend || null, c = row.lead_controls || {};
  if (row.last_active) out.push({ text: "Last active " + agoText(row.last_active, now) });
  if (!sp) return out;
  if (sp.cost_usd !== null && sp.cost_usd !== undefined) {
    out.push({ text: cents(sp.cost_usd) + " so far" + (sp.runs ? " over " + count(sp.runs, "run", "runs") : "") });
  }
  if (sp.turns) out.push({ text: count(sp.turns, "turn", "turns") });
  var b = c.budget !== undefined && c.budget !== null ? c.budget : sp.budget;
  var capped = b !== null && b !== undefined && Number(b) > 0;
  if (key === "running" && sp.run_cost_usd !== null && sp.run_cost_usd !== undefined) {
    out.push({ text: "this run " + cents(sp.run_cost_usd) + (capped ? " of its " + cents(b) + " budget" : " so far") });
  } else if (capped) {
    out.push({ text: "budget " + capMoney(b) + " a run" });
  }
  if (sp.denials) {
    var names = (sp.denied || []).filter(Boolean);
    out.push({ text: plural(sp.denials, "command", "commands") + " refused",
               title: names.length ? "Refused: " + names.join(", ") : "" });
  }
  return out;
}

// ------------------------------------------------------------ the page head

var REST = [["running", "running"], ["starting", "starting"], ["waking", "waking up"],
            ["stopping", "stopping"], ["not_started", "not started"],
            ["stopped", "stopped with nothing to do"], ["unknown", "can't be checked right now"]];

// The page head over the live squads' views [{name, key, typeReason}].
export function headSentence(views) {
  var you = [], resume = [], far = [], type = [], rest = {}, n = 0;
  views.forEach(function (v) {
    if (v.typeReason) type.push(v.name + " needs you because " + v.typeReason);
    if (v.key === "waiting") you.push(v.name);
    else if (v.key === "unreachable") far.push(v.name);
    else if (v.typeReason) return;
    else if (v.key === "has_work" || PROBLEMS.indexOf(v.key) >= 0) resume.push(v.name);
    else { rest[v.key] = (rest[v.key] || 0) + 1; n += 1; }
  });
  var parts = REST.filter(function (r) { return rest[r[0]]; }).map(function (r) { return rest[r[0]] + " " + r[1]; });
  var first = [];
  if (you.length) first.push(listOf(you).join("") + (you.length === 1 ? " is" : " are") + " waiting for you");
  if (resume.length) first.push(listOf(resume).join("") + (resume.length === 1 ? " needs" : " need") + " a resume");
  if (far.length) first.push(listOf(far).join("") + " can't be woken");
  first = first.concat(type);
  if (!first.length) {
    return "Nothing needs you. " + plural(views.length, "squad", "squads") + (parts.length ? ": " + parts.join(", ") : "") + ".";
  }
  return first.join("; ") + "." + (n ? " The other " + n + ": " + parts.join(", ") + "." : "");
}

// ------------------------------------------------------------ the sprint

var LANES = [["backlog", "not started"], ["in_progress", "in progress"], ["review", "in review"],
             ["blocked", "blocked"], ["done", "done"]];

// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

// {label, text, none, segs: [{lane, n}], aria} of a row's `sprint`.
export function sprintView(s) {
  s = s || {};
  var name = sprintText(s.name), label = name || "No active sprint";
  if (s.empty || !s.total) return { label: label, none: "No tasks in " + (name || "this project"), segs: [] };
  var counts = Object.assign({}, s.counts || {});
  counts.done = Math.max(0, (counts.done || 0) - (s.duplicates || 0));
  var text = s.done + " of " + s.total + " done";
  var words = [text], segs = [];
  LANES.forEach(function (l) {
    var k = counts[l[0]] || 0;
    if (!k) return;
    segs.push({ lane: l[0], n: k });
    if (l[0] !== "done") words.push(k + " " + l[1]);
  });
  return { label: label, text: text, none: "", segs: segs,
           aria: (name ? label : "No active sprint, all tasks") + ": " + words.join(", ") };
}
