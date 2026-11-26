// PM local board: why a task needs you, the `pm status` ranking, and the
// "Needs you" strip above the lanes. The predicate itself is needsYou() in
// state.js (it mirrors db.needs_you); this module only imports core.js.
import { ALL, ago, cssEscape, el, isEscalation, needsYou, state, when } from "/core.js";

// db.NEEDS_YOU_RANK: blocked first, then review, then the rest.
var RANK = { blocked: 0, review: 1, in_progress: 2, backlog: 3 };

// The reason shown on badges: "Blocked", "Review" or "Assigned to you".
export function needsReason(t) {
  if (!needsYou(t)) return "";
  if (t.status === "blocked") return "Blocked";
  if (t.status === "review") return "Review";
  return "Assigned to you";
}

// data-reason value for styling: "blocked", "review" or "you".
export function reasonKey(t) {
  return t.status === "blocked" || t.status === "review" ? t.status : "you";
}

function cmp(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

// Same order as `pm status --all`: (rank, priority, project, slug).
export function byNeedsRank(a, b) {
  var ra = RANK[a.status], rb = RANK[b.status];
  ra = ra === undefined ? 9 : ra;
  rb = rb === undefined ? 9 : rb;
  return (ra - rb) || cmp(String(a.priority || ""), String(b.priority || "")) ||
    cmp(String(a.project || ""), String(b.project || "")) ||
    cmp(String(a.slug || ""), String(b.slug || ""));
}

export function badge(t) {
  var b = el("span", "needs-badge", needsReason(t));
  b.dataset.reason = reasonKey(t);
  return b;
}

// A blocked task with owner pm: not a needs-you badge, it waits on the PM.
export var ESCALATION_TITLE = "Escalation: waiting on the PM";
export function escalationBadge(t) {
  if (!isEscalation(t)) return null;
  var b = el("span", "escalation-badge", "Escalation");
  b.title = ESCALATION_TITLE;
  return b;
}

// ------------------------------------------------------------ the strip
// It shows the first SHOWN rows (SHOWN_PHONE at phone width), then one
// "Show all N" / "Show fewer" button; the choice is kept for the session.
// Hidden rows are [hidden] (not focusable, not announced). The rows are one
// Tab stop (roving tabindex): Up/Down/Home/End move between the shown rows.
// The strip sits outside #board, so keys.js's card arrows never see them.
export var PHONE_QUERY = "(max-width: 640px)"; // phone.js's breakpoint
export var SHOWN = 5, SHOWN_PHONE = 3;
var KEY = "pm-needs-expanded";
var mq = window.matchMedia ? window.matchMedia(PHONE_QUERY) : null;
var expanded = false;
try { expanded = window.sessionStorage.getItem(KEY) === "1"; } catch (e) { /* ignore */ }
var rove = null;   // task id of the rows' Tab stop
var last = null;   // the last render's arguments, for a width change or toggle
var bound = null;  // the strip the listeners are on

// How many of `n` ranked rows are shown: all when expanded or few enough.
export function shownCount(n, phone, open) {
  return open ? n : Math.min(n, phone ? SHOWN_PHONE : SHOWN);
}

function shownRows(strip) {
  return Array.prototype.slice.call(strip.querySelectorAll(".needs-list > li:not([hidden]) > .needs-row"));
}

function applyRoving(strip) {
  var rows = shownRows(strip), stop = null;
  rows.forEach(function (b) { if (b.dataset.id === rove) stop = b; });
  stop = stop || rows[0];
  strip.querySelectorAll(".needs-row").forEach(function (b) { b.tabIndex = b === stop ? 0 : -1; });
  return stop;
}

function onKey(e) {
  var b = e.target, k = e.key;
  if (!b.classList || !b.classList.contains("needs-row") || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (k !== "ArrowDown" && k !== "ArrowUp" && k !== "Home" && k !== "End") return;
  e.preventDefault();
  e.stopPropagation();
  var rows = shownRows(bound), at = rows.indexOf(b);
  var next = k === "Home" ? rows[0] : k === "End" ? rows[rows.length - 1] : rows[at + (k === "ArrowDown" ? 1 : -1)];
  if (next) {
    next.focus({ preventScroll: true });
    next.scrollIntoView({ block: "nearest" });
  }
}

function onFocus(e) {
  var b = e.target;
  if (!b.classList || !b.classList.contains("needs-row") || b.dataset.id === rove) return;
  rove = b.dataset.id;
  applyRoving(bound);
}

function bind(strip) {
  if (bound === strip) return;
  bound = strip;
  strip.addEventListener("keydown", onKey);
  strip.addEventListener("focusin", onFocus);
}

function rerender() {
  if (last && last.strip.isConnected) renderNeedsStrip(last.strip, last.tasks, last.open);
}

if (mq) {
  if (mq.addEventListener) mq.addEventListener("change", rerender);
  else if (mq.addListener) mq.addListener(rerender);
}

function moreButton(n) {
  var m = el("button", "needs-more", expanded ? "Show fewer" : "Show all " + n);
  m.type = "button";
  m.id = "needs-more";
  m.setAttribute("aria-controls", "needs-list");
  m.setAttribute("aria-expanded", expanded ? "true" : "false");
  m.addEventListener("click", function () {
    expanded = !expanded;
    try { window.sessionStorage.setItem(KEY, expanded ? "1" : ""); } catch (e) { /* ignore */ }
    rerender();
    var again = document.getElementById("needs-more");
    if (again) again.focus({ preventScroll: true });
  });
  return m;
}

// Fill the strip with `tasks` (already filtered to the ones needing you),
// ranked like the CLI. Empty: the strip has no children and stays hidden.
// Focus on a row (by task id) or on the button survives the re-render.
export function renderNeedsStrip(strip, tasks, open) {
  last = { strip: strip, tasks: tasks, open: open };
  bind(strip);
  var active = document.activeElement;
  var inside = !!active && strip.contains(active) && !!active.classList;
  var focusedId = inside && active.classList.contains("needs-row") ? active.dataset.id : null;
  var moreFocused = inside && active.classList.contains("needs-more");
  if (!tasks.length) {
    strip.hidden = true;
    strip.replaceChildren();
    return;
  }
  var ranked = tasks.slice().sort(byNeedsRank);
  var shown = shownCount(ranked.length, !!mq && mq.matches, expanded);
  var h = el("h2", "needs-strip-title", "Needs you");
  h.id = "needs-strip-title";
  h.append(el("span", "count", ranked.length));
  var list = el("ol", "needs-list");
  list.id = "needs-list";
  ranked.forEach(function (t, i) {
    var li = el("li");
    li.hidden = i >= shown;
    li.append(row(t, open));
    list.append(li);
  });
  strip.replaceChildren(h, list);
  if (ranked.length > shownCount(ranked.length, !!mq && mq.matches, false)) strip.append(moreButton(ranked.length));
  strip.hidden = false;
  var stop = applyRoving(strip);
  if (!inside) return;
  var more = document.getElementById("needs-more");
  var again = focusedId && strip.querySelector('.needs-list > li:not([hidden]) > .needs-row[data-id="' + cssEscape(focusedId) + '"]');
  var target = again || (moreFocused && more) || stop;
  if (target) target.focus({ preventScroll: true });
}

function row(t, open) {
  var b = el("button", "needs-row");
  b.type = "button";
  b.dataset.id = t.id;
  b.dataset.reason = reasonKey(t);
  b.tabIndex = -1; // applyRoving() picks the one Tab stop
  b.setAttribute("aria-haspopup", "dialog");
  if (state.pending[t.id]) b.classList.add("saving");
  var title = t.title || "Untitled task";
  if (t.priority) b.append(el("span", "pri " + t.priority, t.priority));
  b.append(el("span", "needs-row-title", title));
  var meta = el("span", "needs-row-meta");
  meta.append(badge(t));
  if (state.project === ALL && t.project) meta.append(el("span", "proj", t.project));
  var age = t.updated ? ago(t.updated) : "";
  if (age) {
    var time = el("time", "needs-age", age);
    time.dateTime = t.updated;
    time.dataset.ts = t.updated; // tickAgo() (reconcile.js)
    time.title = "Updated " + when(t.updated);
    meta.append(time);
  }
  b.append(meta);
  b.setAttribute("aria-label", (t.priority ? t.priority + " " : "") + title + ", " +
                 needsReason(t) + (age ? ", updated " + age : ""));
  b.addEventListener("click", function () { open(t.id, b); });
  return b;
}
