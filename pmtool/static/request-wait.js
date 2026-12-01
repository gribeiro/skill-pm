// PM local board: how long a request has waited for the PM, and when the
// PM last checked. On each request waiting on the PM (pm_heard "waiting",
// pmtool/request_waiting.py), the Requests panel (requests.js) and the Ask
// the PM box (ask-view.js) show
//   - "Waiting for the PM for 4 min", counted from the view's
//     pm_waiting.since (a list row's waiting_since);
//   - "The PM last checked 2 min ago" (pm_checked: when the PM session last
//     ran pm status, pm orient or pm request list --open) or "No PM session
//     has checked since you sent this". The check is written at most once a
//     minute (request_waiting.CHECK_EVERY_S), so a later check may be
//     unrecorded for up to that minute: under it the line says "The PM
//     checked in the last minute", and a check written up to a minute
//     before the wait began is not taken as "none since";
//   - whether a PM is there (pm_session, pmtool/pm_presence.py): waiting
//     (a live pm request wait: within a minute), running (no wait, but it
//     ran a pm command in the last 10 min: between waits), quiet (it may
//     be on long work) or gone (nobody), said as an alert with what to do.
// Once the PM replies: "The PM replied after 6 min" (pm_reply_wait).
// Roadmap goals you approved wait on the PM too (roadmap-rows.js): with
// `goals` (how many) on the object, the same lines speak of the goals
// ("No PM session has checked since you approved these goals"); `words`
// (an object like words()'s) gives other words: the roadmap's new run
// order (roadmap-pm-order.js). For all,
// the check line is left out while no session runs and none has checked
// since (the alert says it).
// The lines are plain text (no live region: the minutes tick without being
// announced; requests.js announces the reply). While a line shows, it is
// updated in place every 30 s, and GET /api/projects/<p>/pm-check refreshes
// the last check and the session without refetching the requests.
import { api, el, enc, feature } from "/core.js";

var TICK_MS = 30000;
var START = "run /pm in your agent in this project";
var CHECK_EVERY = 60000; // pmtool/request_waiting.py CHECK_EVERY_S
var shown = [];          // [{node, r}]: the lines on the page
var timer = null;

function ms(iso) { var t = Date.parse(iso || ""); return isNaN(t) ? null : t; }

// "less than a minute", "4 min", "1 h 30 min", "3 days".
export function span(d) {
  var m = Math.max(0, Math.floor(d / 60000));
  if (m < 1) return "less than a minute";
  if (m < 60) return m + " min";
  var h = Math.floor(m / 60);
  if (h < 48) return h + " h" + (m % 60 ? " " + (m % 60) + " min" : "");
  return Math.floor(h / 24) + " days";
}

// "just now", "4 min ago" (roadmap-rows.js says when the PM saw a goal).
export function since(iso, now) {
  var t = ms(iso);
  if (t === null) return "";
  return now - t < 60000 ? "just now" : span(now - t) + " ago";
}

function project(r) { return r.project || (r.request && r.request.project) || null; }

function waitSince(r) { return (r.pm_waiting && r.pm_waiting.since) || r.waiting_since || null; }

export function isWaiting(r) { return !!r && r.pm_heard === "waiting" && !!waitSince(r); }

// The words for a request, or for `n` approved roadmap goals.
function words(n) {
  if (!n) return { nocheck: "No PM session has checked since you sent this",
                   nobody: "No PM session is running, so nobody will read this until you start one: ",
                   ifso: "If it has, nobody will read this until you start one: ", reads: "reads this",
                   soon: "picks this up" };
  var it = n === 1 ? "this goal" : "these goals";
  return { nocheck: "No PM session has checked since you approved " + it,
           nobody: "No PM session is running, so nobody will see " + it + " until you start one: ",
           ifso: "If it has, nobody will see " + it + " until you start one: ", reads: "sees " + it,
           soon: "sees " + it };
}

// The lines for a request waiting on the PM: {wait, check, note, alert}
// ("" when a line has nothing to say; alert: note is the no-PM alert).
// With r.goals, the lines for that many roadmap goals (words()).
export function waitTexts(r, now) {
  now = now === undefined ? Date.now() : now;
  var start = ms(waitSince(r)), out = { wait: "", check: "", note: "", alert: false };
  if (start === null) return out;
  out.wait = "Waiting for the PM for " + span(now - start);
  var s = r.pm_session, w = r.words || words(r.goals);
  if (!s) return out;  // hosts are off: nobody is recorded
  // seen: a check surely after the start (the notes say what happens
  // next only without one); both times are whole seconds, so a check in
  // the start's own second may have come before it and is not one;
  // maybe: one the write limit may have hidden after it, so the line
  // gives the check's time, not "none since".
  var checked = ms(r.pm_checked), seen = checked !== null && checked > start;
  var maybe = checked !== null && checked + CHECK_EVERY > start;
  out.check = maybe ? checkText(checked, now) : w.nocheck;
  if (s.state === "gone") {
    out.alert = true;
    if (!maybe) out.check = "";  // the alert says it (requests and goals alike)
    out.note = s.why === "stale"
      ? "The PM session hasn't run a pm command for " + span(now - ms(s.last_seen)) + ": it may have stopped. " + w.ifso + START
      : w.nobody + START;
  } else if (!seen && s.state === "waiting") {
    out.note = "A PM session is running and waiting for requests: it " + w.soon + " within a minute";
  } else if (!seen && s.state === "running") {
    // Between waits: handling what woke it (pmtool/pm_presence.py).
    out.note = "A PM session is running (it last ran a pm command " + since(s.last_seen, now) + ") and " +
               w.reads + " at its next check";
  } else if (!seen) {
    out.note = "The PM session last ran a pm command " + since(s.last_seen, now) +
               ": it may be on long work, and " + w.reads + " when it next checks";
  }
  return out;
}

// True whatever the write limit hid: "The PM checked in the last minute"
// while the stored check is under a minute old, else "The PM last checked
// 2 min ago".
function checkText(t, now) {
  return now - t < CHECK_EVERY ? "The PM checked in the last minute" : "The PM last checked " + span(now - t) + " ago";
}

// "The PM replied after 6 min" (or "The PM replied" without the times).
export function replyText(r) {
  var w = r && r.pm_reply_wait, a = w && ms(w.at), b = w && ms(w.since);
  if (a === null || b === null || !w) return "The PM replied";
  return "The PM replied after " + span(a - b);
}

// The lines as an element (a <div> of <p>s, or inside a button a <span>
// of block spans), or null when the request doesn't wait on the PM.
export function waitLines(r, inline) {
  if (!isWaiting(r)) return null;
  var tag = inline ? "span" : "p", box = el(inline ? "span" : "div", "req-wait");
  ["wait", "check", "note"].forEach(function (k) {
    var line = el(tag, "req-wait-line req-wait-" + k);
    box.append(line);
  });
  paint(box, r);
  shown.push({ node: box, r: r });
  if (!timer) timer = setInterval(tick, TICK_MS);
  return box;
}

function paint(box, r) {
  var t = waitTexts(r), lines = box.children;
  [t.wait, t.check, t.note].forEach(function (text, i) {
    if (lines[i].textContent !== text) lines[i].textContent = text;
    lines[i].hidden = !text;
  });
  box.classList.toggle("is-alert", t.alert);
}

function tick() {
  shown = shown.filter(function (s) { return s.node.isConnected; });
  if (!shown.length) { clearInterval(timer); timer = null; return; }
  shown.forEach(function (s) { paint(s.node, s.r); });
  if (document.hidden) return;
  var projects = {};
  shown.forEach(function (s) { if (s.r.pm_session && project(s.r)) projects[project(s.r)] = true; });
  Object.keys(projects).forEach(function (p) {
    api("GET", "/api/projects/" + enc(p) + "/pm-check").then(function (d) {
      shown.forEach(function (s) {
        if (project(s.r) !== p) return;
        s.r.pm_checked = d.pm_checked;
        s.r.pm_session = d.pm_session;
        paint(s.node, s.r);
      });
    }, function () { /* the next tick tries again */ });
  });
}

feature({ name: "request-wait", order: 205, ui: { requestWaitLines: waitLines, requestReplyText: replyText } });
