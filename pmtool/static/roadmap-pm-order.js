// PM local board: has the PM seen the run order you changed? (the roadmap's
// pm_order, docs/roadmap.md, section 16). When you move a planned goal the
// sprints' run order changes and the PM is woken; it says it saw the new
// order with pm roadmap ack --order --note "...". The Planned group, where
// you drag, says which it is, as an approved goal says whether the PM saw it
// (roadmap-rows.js pmLine, the same marks):
//   - waiting: "The PM hasn't seen the new order yet (since 21:31)", then
//     the request wait lines (request-wait.js) in the order's words: how
//     long it has waited, when the PM last checked, and whether a PM session
//     runs ("No PM session is running, so nobody will see the new order
//     until you start one: ...");
//   - seen: "The PM saw the new order at 21:40: <its note>" and how long ago.
//     The note is the PM's text: set as text, never as markup. Left out once
//     the sprint it named as next has closed (it is history then);
//   - unchanged (moves the PM never saw were undone) or none: nothing.
// A later move puts it back to waiting (the server's rule). The page reloads
// the roadmap on every roadmap_item event (roadmap.js), the ack included, so
// the line changes without a reload; it is rebuilt only when what it says
// changes, and a change to seen while the page is open is announced.
import { api, el, enc, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { since, waitLines } from "/request-wait.js";

var WORDS = {
  nocheck: "No PM session has checked since you changed the order",
  nobody: "No PM session is running, so nobody will see the new order until you start one: ",
  ifso: "If it has, nobody will see the new order until you start one: ",
  reads: "sees the new order", soon: "sees the new order"
};

var box = null, sig = "", lastState = null, lastProject = null, ticker = null;

function ms(iso) { var t = Date.parse(iso || ""); return isNaN(t) ? null : t; }

// "21:40" today, "29 Nov, 21:40" another day (the viewer's clock).
export function clock(iso, now) {
  var t = ms(iso);
  if (t === null) return "";
  var d = new Date(t), n = new Date(now === undefined ? Date.now() : now);
  var hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === n.toDateString()) return hm;
  return d.toLocaleDateString([], { day: "numeric", month: "short" }) + ", " + hm;
}

// What the page says for `o` (the roadmap's pm_order), or null for nothing:
// {seen: "yes"|"no", text, at} (`at`: the time the "ago" counts from).
export function orderWords(o, sprints, now) {
  if (!o) return null;
  if (o.state === "waiting" && o.pm_waiting && o.pm_waiting.since) {
    var s = clock(o.pm_waiting.since, now);
    return { seen: "no", text: "The PM hasn't seen the new order yet" + (s ? " (since " + s + ")" : ""), at: "" };
  }
  if (o.state !== "seen" || !o.pm_ack) return null;
  var ack = o.pm_ack, nxt = ack.next_sprint, done = (sprints || []).some(function (x) { return x.name === nxt && x.status === "closed"; });
  if (nxt && done) return null;
  var at = clock(ack.at, now), note = ack.note ? String(ack.note) : "";
  return { seen: "yes", text: "The PM saw the new order" + (at ? " at " + at : "") + (note ? ": " + note : ""), at: ack.at || "" };
}

function stamp(n) {
  var t = n.dataset.at ? since(n.dataset.at, Date.now()) : "";
  if (n.textContent !== t) n.textContent = t;
}
function tick() {
  if (!box || !box.isConnected) { clearInterval(ticker); ticker = null; return; }
  box.querySelectorAll(".rm-pm-when").forEach(stamp);
}

function line(w) {
  var p = el("p", "rm-pm rm-pm-order-line"), mark = el("span", "rm-pm-mark"), body = el("span", "rm-pm-body");
  p.dataset.seen = w.seen;
  mark.setAttribute("aria-hidden", "true");
  var when = el("span", "rm-pm-when");
  when.dataset.at = w.at;
  stamp(when);
  body.append(el("span", "rm-pm-text", w.text), " ", when);
  p.append(mark, body);
  return p;
}

// Paint into `group` (the Planned group's section), right above its list,
// from `d` (the roadmap). Called on every paint of the list.
export function paintPmOrder(group, d) {
  var o = d && d.pm_order, w = orderWords(o, state.sprints);
  if (lastProject !== state.project) { lastProject = state.project; lastState = null; }
  var s = JSON.stringify([state.project, w && w.seen, w && w.text, o && o.pm_waiting && o.pm_waiting.since]);
  if (s === sig && (!box || box.isConnected)) return;
  var was = lastState;
  sig = s;
  lastState = w ? w.seen : null;
  if (box) { box.remove(); box = null; }
  if (!w) return;
  box = el("div", "rm-pm-order");
  box.dataset.state = o.state;
  box.append(line(w));
  var list = group.querySelector(".rm-order-note") || group.querySelector(".rm-list");
  group.insertBefore(box, list);
  if (!ticker) ticker = setInterval(tick, 30000);
  if (w.seen === "yes" && was === "no") announce(w.text);
  if (w.seen !== "no") return;
  // The PM's presence, as for goals waiting on it: refreshed by
  // request-wait.js every 30 s while the lines show.
  var r = { project: state.project, pm_heard: "waiting", pm_waiting: { since: o.pm_waiting.since },
            pm_checked: null, pm_session: null, words: WORDS };
  var mine = box, lines = waitLines(r);
  if (!lines) return;
  lines.classList.add("rm-wait");
  mine.append(lines);
  api("GET", "/api/projects/" + enc(state.project) + "/pm-check").then(function (c) {
    if (box !== mine) return;
    r.pm_checked = c.pm_checked;
    r.pm_session = c.pm_session;
    var fresh = waitLines(r);
    fresh.classList.add("rm-wait");
    lines.replaceWith(fresh);
    lines = fresh;
  }, function () { /* the lines still say how long it has waited */ });
}

feature({ name: "roadmap-pm-order", order: 802, ui: { paintRoadmapPmOrder: paintPmOrder } });
