// PM local board: the Insights page's "Suggested plugins" section, under the
// findings (docs/spikes/plugin-suggestions.md, sections 5, 6, 9 and 10).
// Work the project keeps repeating, counted from its own rows with no
// model (GET /api/plugin-suggestions/<project>), each with its sentence,
// what was counted and in which sprints (never hours), its evidence, and
// the user's three answers: Create it (one confirmation first, in
// insights-plugins-create.js), Not now and Never suggest this again
// (POST .../answer). Right after Not now or Never the suggestion's place
// keeps a line with Undo; "Show answered" lists every answer with Undo.
// A created suggestion shows its task and that task's state, then that
// the plugin arrived, not enabled (the `arrived` event that
// plugin-suggest-arrives-disabled logs at pm merge). Too little history,
// or nothing found: the payload's one line instead.
// A device on the network sees the suggestions but no answer buttons: the
// server answers only this computer (lan_rules.LOOPBACK_ONLY).
// Every word from the project (task slugs, sprint names, sentences) is set
// with textContent. A poll rebuilds only the rows whose content changed;
// the focus and an open "and N more" survive it, and after each answer the
// focus goes to what the answer left (its Undo, the filed task, the
// suggestion back).
import { $, ALL, api, el, enc, errorText, feature, state } from "/core.js";
import { say } from "/undo.js";
import { about, item, made, receipt, answeredRow } from "/insights-plugins-rows.js";
import { openCreate } from "/insights-plugins-create.js";

var OTHER_MS = 4000;
var sec, sub, status, note, away, list, more, ansBox, ansList;
var data = null, dataKey = null, inflight = null, stale = true, failed = null;
var network = null, showAll = false, wasOn = false, timer = null;
var asked = 0, got = 0;   // loads sent, and the newest one painted
var rows = new Map();       // row key -> {sig, li}
var opened = new Set();     // "<id>|<group>": an "and N more" left open
var busy = new Set();       // ids with an answer on its way
var errors = new Map();     // id -> the line under its buttons
var receipts = new Map();   // id -> {answer, s, at}: Not now / Never just now
var filed = {};             // slug -> status Create answered with, until the poll brings the task
var want = null;            // {id, k, after}: where an answer wants the focus, once load `after` is in

function build() {
  var view = $("insights-view");
  if (!view) return;
  sec = el("section", "ins-plugins");
  sec.id = "ins-plugins";
  sec.setAttribute("aria-labelledby", "psg-title");
  sec.hidden = true;
  var head = el("div", "psg-head"), t = el("div"), h = el("h2", null, "Suggested plugins");
  h.id = "psg-title";
  h.tabIndex = -1;
  sub = el("p", "psg-sub", "Work this project keeps repeating, counted from its tasks, knowledge base and requests. " +
    "Nothing is built until you choose Create it, and a plugin built from a suggestion arrives disabled.");
  t.append(h, sub);
  more = el("button", "psg-all", "Show answered");
  more.type = "button";
  more.dataset.k = "show-all";
  more.setAttribute("aria-expanded", "false");
  more.setAttribute("aria-controls", "psg-answered");
  more.addEventListener("click", function () {
    showAll = !showAll;
    more.setAttribute("aria-expanded", String(showAll));
    more.textContent = showAll ? "Hide answered" : "Show answered";
    load();
  });
  head.append(t, more);
  status = el("p", "psg-status");
  status.setAttribute("role", "status");
  note = el("p", "psg-note");
  note.hidden = true;
  away = el("p", "psg-away", "You can answer these on the computer that runs the board, not from a device on the network.");
  away.hidden = true;
  list = el("ol", "psg-list");
  list.setAttribute("aria-label", "Suggested plugins, most repeated first");
  ansBox = el("section", "psg-answered");
  ansBox.id = "psg-answered";
  ansBox.setAttribute("aria-labelledby", "psg-ans-title");
  ansBox.hidden = true;
  var ah = el("h3", null, "Answered");
  ah.id = "psg-ans-title";
  ansList = el("ol", "psg-list psg-ans-list");
  ansBox.append(ah, ansList);
  sec.append(head, status, note, away, list, ansBox);
  view.append(sec);
}

// ------------------------------------------------------------ loading

function hasProject() { return !!state.project && state.project !== ALL; }
function key() { return state.project + "|" + (showAll ? 1 : 0); }

function load() {
  if (!sec || !hasProject()) return;
  if (network === null) {
    network = false;
    api("GET", "/api/lan").then(function (d) {
      network = !!(d && d.this_device && d.this_device.network);
      rows.forEach(function (r) { r.sig = null; });
      paint();
    }, function () { /* not known: this computer */ });
  }
  var k = key();
  if (inflight === k) { stale = true; return; }
  inflight = k;
  stale = false;
  var n = ++asked;
  api("GET", "/api/plugin-suggestions/" + enc(state.project) + "?all=" + (showAll ? 1 : 0)).then(function (d) {
    if (inflight !== k) return;
    inflight = null;
    failed = null;
    got = n;
    data = d;
    dataKey = k;
    paint();
    if (stale && state.view === "insights") load();
  }, function (err) {
    if (inflight !== k) return;
    inflight = null;
    failed = err;
    paint();
  });
  paint();
}

// ------------------------------------------------------------ answers

function post(s, answer, dry) {
  return api("POST", "/api/plugin-suggestions/" + enc(state.project) + "/answer",
             { id: s.id, answer: answer, dry_run: !!dry });
}

var SAID = { later: "Put off: it comes back after 5 more sprints, or sooner if it comes up more",
             never: "Turned down for good: it will not be suggested again" };

// Not now, Never suggest this again, Undo. The button that was pressed
// keeps the focus (aria-disabled, not disabled: Chrome sends the focus of
// a disabled button to the page body) until the answer is in.
function answer(s, kind) {
  if (busy.has(s.id) || network) return;
  busy.add(s.id);
  errors.delete(s.id);
  var at = list.querySelector('[data-id="' + cssId(s.id) + '"]');
  var index = at ? Array.prototype.indexOf.call(list.children, at) : -1;
  repaintRow(s.id);
  post(s, kind).then(function () {
    busy.delete(s.id);
    // The next load is the first to know the answer (one on its way now
    // was asked before it).
    var after = asked + 1;
    if (kind === "undo") {
      receipts.delete(s.id);
      want = { id: s.id, k: "create", after: after };
      say("Answer taken back: the suggestion about " + about(s) + " can show again");
    } else {
      receipts.set(s.id, { answer: kind, s: s, index: index, after: after });
      want = { id: s.id, k: "undo", after: after };
      say(SAID[kind]);
    }
    load();
  }, function (err) {
    busy.delete(s.id);
    errors.set(s.id, errorText(kind === "undo" ? "Couldn't take the answer back: " : "Couldn't save your answer: ", err));
    want = { id: s.id, k: kind, after: 0 };
    if (err && err.status === 409) load();
    repaintRow(s.id);
    paint();
  });
}

function create(s, from) {
  if (busy.has(s.id) || network) return;
  openCreate(s, from, { dryRun: function () { return post(s, "create", true); },
                        confirm: function () { return post(s, "create"); } }, function (out) {
    var m = (out && out.made) || {};
    if (m.kind === "task" && m.slug) filed[m.slug] = m.status || "backlog";
    want = { id: s.id, k: "made", after: asked + 1 };
    say(m.kind === "kb" ? "Convention added: " + m.slug
        : "Filed " + m.slug + " for the PM; the plugin arrives disabled");
    load();
  });
}

var acts = { answer: answer, create: create, opened: opened, busy: busy, errors: errors };

// ------------------------------------------------------------ painting

function cssId(id) { return String(id).replace(/["\\]/g, "\\$&"); }

function taskStatus(slug) {
  var t = slug && (state.tasks || []).find(function (x) { return x.id === state.project + "--" + slug; });
  return t ? t.status : (slug && filed[slug]) || null;
}

// One row for each thing to show, in order, with what it is drawn from.
function wanted() {
  var out = [], d = data && dataKey === key() ? data : null;
  if (!d) return out;
  var answered = d.answered || [];
  // Not now / Never just pressed: a line where the suggestion was (data
  // loaded before the answer still lists it open).
  receipts.forEach(function (r, id) {
    if (got >= r.after && (d.suggestions || []).some(function (s) { return s.id === id; })) receipts.delete(id);
  });
  var open = (d.suggestions || []).filter(function (s) { return !receipts.has(s.id); });
  open.forEach(function (s) { out.push({ key: "s:" + s.id, id: s.id, make: item, s: s }); });
  receipts.forEach(function (r, id) {
    var row = { key: "r:" + id, id: id, make: receipt, s: r.s, r: r };
    out.splice(Math.max(0, Math.min(r.index < 0 ? out.length : r.index, out.length)), 0, row);
  });
  answered.forEach(function (s) {
    if (s.answer && s.answer.answer === "create") out.push({ key: "m:" + s.id, id: s.id, make: made, s: s, st: taskStatus(s.answer.task) });
  });
  return out;
}

function sigOf(w) {
  return JSON.stringify([w.s, w.r && w.r.answer, w.st || null, busy.has(w.id), errors.get(w.id) || null, network]);
}

// Draw `items` into `box`, reusing each row whose content is unchanged.
function draw(box, items) {
  var before = null, seen = new Set();
  items.forEach(function (w) {
    seen.add(w.key);
    var s = sigOf(w), old = rows.get(w.key), li;
    if (old && old.sig === s && old.li.parentNode === box) li = old.li;
    else {
      li = w.make(w, acts);
      li.dataset.id = w.id;
      if (old) old.li.replaceWith(li);
      rows.set(w.key, { sig: s, li: li });
    }
    var at = before ? before.nextSibling : box.firstChild;
    if (at !== li) box.insertBefore(li, at);
    before = li;
  });
  return seen;
}

function repaintRow(id) {
  rows.forEach(function (r, k) { if (k.slice(2) === id) r.sig = null; });
  paint();
}

function paint() {
  if (!sec || state.view !== "insights") return;
  if (!hasProject()) { sec.hidden = true; return; }
  sec.hidden = false;
  acts.network = !!network;
  var d = data && dataKey === key() ? data : null;
  var keep = data && data.project === state.project ? data : null;
  status.textContent = failed ? errorText("Couldn't load the plugin suggestions: ", failed, ". Trying again with the next change.")
    : d || keep ? "" : "Counting what repeats…";
  status.hidden = !status.textContent;
  var shown = d || keep;
  var text = shown && shown.note ? shown.note : "";
  if (note.textContent !== text) note.textContent = text;
  note.hidden = !text;
  away.hidden = !(network && shown && (shown.suggestions || []).length);
  more.hidden = !(shown && shown.history && shown.history.enough);
  if (!d) {
    if (!keep) { clear(); }
    focusWanted();
    return;
  }
  // Which control of which row has the focus: a rebuilt or moved row
  // loses it, and gets it back on the same control (its data-k).
  var a = document.activeElement, mark = null;
  rows.forEach(function (r, k) { if (!mark && a && r.li.contains(a)) mark = { key: k, k: a.dataset.k || null }; });
  var seen = draw(list, wanted());
  var later = showAll ? (d.answered || []).filter(function (s) { return s.answer && s.answer.answer !== "create"; }) : [];
  var aseen = draw(ansList, later.map(function (s) { return { key: "a:" + s.id, id: s.id, make: answeredRow, s: s }; }));
  ansBox.hidden = !showAll;
  if (showAll && !later.length) {
    if (!ansList.querySelector(".psg-empty")) ansList.append(el("li", "psg-empty", "No suggestion is put off or turned down."));
  } else { var e = ansList.querySelector(".psg-empty"); if (e) e.remove(); }
  rows.forEach(function (r, k) {
    if (seen.has(k) || aseen.has(k)) return;
    r.li.remove();
    rows.delete(k);
  });
  list.hidden = !list.children.length;
  var now = document.activeElement;
  if (mark && (!now || now === document.body) && !want) {
    var r = rows.get(mark.key), to = r && mark.k ? r.li.querySelector('[data-k="' + cssId(mark.k) + '"]') : null;
    (to || (r && r.li) || $("psg-title")).focus({ preventScroll: true });
  }
  focusWanted();
}

// After an answer: its Undo, the created row's task, or the suggestion
// back. Only while the user has not gone elsewhere since.
function focusWanted() {
  if (!want || got < want.after) return;
  var a = document.activeElement;
  if (a && a !== document.body && !sec.contains(a)) { want = null; return; }
  var w = want, li = null;
  want = null;
  rows.forEach(function (r) { if (r.li.dataset.id === w.id && r.li.isConnected && !li) li = r.li; });
  var to = li && (li.querySelector('[data-k="' + w.k + '"]') || (w.k === "made" && li.querySelector("a, button")) ||
                  li.querySelector("button:not([aria-disabled='true'])"));
  if (!to) { to = $("psg-title"); }
  to.focus({ preventScroll: true });
  var r = to.getBoundingClientRect();
  if (r.bottom < 0 || r.top > innerHeight) to.scrollIntoView({ block: "center" });
}

function clear() {
  rows.forEach(function (r) { r.li.remove(); });
  rows.clear();
  list.hidden = true;
  ansBox.hidden = true;
}

function render() {
  if (!sec) return;
  var on = state.view === "insights";
  var justOn = on && !wasOn;
  wasOn = on;
  if (!on) { receipts.clear(); return; }
  if (hasProject() && (justOn || stale || (dataKey !== key() && inflight !== key()))) {
    if (data && data.project !== state.project) { receipts.clear(); errors.clear(); clear(); }
    load();
  }
  paint();
}

// An answer (or a plugin's arrival) changes the section at once; other
// changes may change what repeats, a little later.
function onEvents(events) {
  var mine = events.some(function (e) { return e.kind === "plugin_suggestion"; });
  var other = events.some(function (e) { return e.kind !== "plugin_suggestion"; });
  if (mine) { if (state.view === "insights") load(); else stale = true; }
  if (other && !timer) {
    timer = setTimeout(function () {
      timer = null;
      if (state.view === "insights") load(); else stale = true;
    }, OTHER_MS);
  }
}

feature({ name: "insights-plugins", order: 546, bind: build, render: render, onEvents: onEvents });
