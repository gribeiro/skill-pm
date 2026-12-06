// PM local board: the squad views. /squads lists one row per squad, by
// name (docs/design/squads.md section 3): the lead's state in a word, since
// when, the squad's goal, one sentence of what it does or needs, the
// active sprint's progress, a quiet meta line and the action group; the
// supervisor's "No squad" row last. The page head's sentence names the
// squads that need you. The words are squad-state.js's; the actions
// squad-lead-actions.js's; Messages is squad-thread-entry.js's and Archive
// squad-archive.js's (they put their buttons in the row's action group).
// Rows are updated in place, so focus, an open confirm and a poll get along.
// Also the squad filter that switches the board to /squad/<name>.
import {
  $, ALL, el, feature, go, hasSquads, routeUrl, squadLabel, state
} from "/core.js";
import { openAsk } from "/ask.js";
import { openDetail } from "/detail.js";
import { questionFor } from "/squad-thread-data.js";
import { agoText, headSentence, leadView, money, sprintView } from "/squad-state.js";
import { paintActions } from "/squad-lead-actions.js";
import { paintTypeRow } from "/squad-type.js";
import { notes } from "/squad-type-words.js";

var squadSel = $("squad"), squadsGrid = $("squads-grid");
var rows = {};   // name -> {node, p: its parts, view: squad-state.js leadView}

export function renderSquadPicker() {
  var wrap = $("squad-wrap");
  var board = state.project !== ALL && (hasSquads() || state.squad !== ALL);
  wrap.hidden = !(board && state.view === "board");
  // Filled off the Board too: nav-room.js measures the header as the
  // Board's on every view, this picker as wide as it is there.
  if (!board) return;
  squadSel.textContent = "";
  squadSel.append(new Option("All squads", ALL));
  var known = {};
  known[ALL] = true;
  state.squadRows.forEach(function (r) {
    known[r.name] = true;
    squadSel.append(new Option(squadLabel(r.name), r.name));
  });
  // An archived squad is listed only while it is the one picked.
  var gone = (state.squadArchived || []).indexOf(state.squad) >= 0 ? " (archived)" : " (unknown)";
  if (!known[state.squad]) squadSel.append(new Option(state.squad + gone, state.squad));
  squadSel.value = state.squad;
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

function routeLink(text, url, cls) {
  var a = el("a", cls, text);
  a.href = url;
  a.dataset.route = "";
  return a;
}

function safe(name) { return String(name).replace(/[^\w-]/g, "_"); }

// A task title that opens its sheet (the board's task links).
function taskButton(slug, title) {
  var b = el("button", "link task-link", title || slug);
  b.type = "button";
  b.dataset.slug = slug;
  b.addEventListener("click", function () {
    var task = state.tasks.filter(function (x) { return x.slug === slug; })[0];
    if (task) openDetail(task.id);
  });
  return b;
}

// Children of `node` rebuilt only when `sig` changed; a focused task link
// or link inside gets its focus back.
function fill(node, sig, build) {
  if (node.dataset.sig === sig) return;
  var a = document.activeElement, k = a && node.contains(a) ? a.dataset.slug || a.className : null;
  node.dataset.sig = sig;
  node.replaceChildren.apply(node, build());
  if (k) {
    var back = [].filter.call(node.querySelectorAll("button, a"), function (n) { return (n.dataset.slug || n.className) === k; })[0];
    if (back) back.focus({ preventScroll: true });
  }
}

// A sentence's parts (squad-state.js) as nodes: task links, the quoted
// question, code. The squad's page head uses it too (squad-page-head.js).
export function sayParts(parts) {
  return parts.map(function (p) {
    if (typeof p === "string") return document.createTextNode(p);
    if (p.task) return taskButton(p.task.slug, p.task.title);
    if (p.quote) return el("q", null, p.quote);
    return el("code", null, p.code);
  });
}

// "1 task needs you": a link to the squad's board with Needs you on.
function needsLink(r) {
  var a = routeLink(plural(r.needs_you, "task needs you", "tasks need you"), routeUrl("board", r.name), "sq-needs");
  a.addEventListener("click", function () { state.needsOnly = true; });
  return a;
}

function metaParts(r, now) {
  var out = [];
  function fact(node) {
    if (out.length) out.push(el("span", "sr-only", ", "));
    out.push(node);
  }
  if (r.needs_you) fact(needsLink(r));
  var esc = r.escalations || 0;
  if (esc) fact(el("span", "sq-esc", plural(esc, "task waits", "tasks wait") + " on the PM"));
  if (r.supervisor) return out;
  if (r.last_active) fact(el("span", null, "Last active " + agoText(r.last_active, now)));
  else fact(el("span", null, "Never run"));
  var cost = r.spend ? money(r.spend.cost_usd) : "";
  if (cost) fact(el("span", "sq-cost", cost + " so far"));
  return out;
}

function sprintParts(r) {
  var s = sprintView(r.sprint);
  if (s.none) return [el("span", "sq-sprint-none", s.none)];
  var band = el("div", "sq-band");
  band.setAttribute("role", "img");
  band.setAttribute("aria-label", s.aria);
  s.segs.forEach(function (g) {
    var seg = el("span", "sq-seg");
    seg.dataset.lane = g.lane;
    seg.style.flexGrow = String(g.n);
    band.append(seg);
  });
  var label = el("span", "sq-sprint-label", s.label), text = el("span", "sq-sprint-text", s.text);
  label.setAttribute("aria-hidden", "true");
  text.setAttribute("aria-hidden", "true");
  return [label, text, band];
}

function make(r) {
  var id = safe(r.name), node = el("article", "squad-card sq-row" + (r.supervisor ? " supervisor" : ""));
  node.dataset.squad = r.name;
  var p = {
    name: el("h3", "sq-name"), state: el("div", "sq-state"), goal: el("p", "sq-goal"),
    say: el("p", "sq-say"), meta: el("p", "sq-meta meta-line"), sprint: el("div", "sq-sprint"),
    acts: el("div", "sq-acts"), conf: el("div", "sq-conf")
  };
  var a = routeLink(squadLabel(r.name), routeUrl("board", r.name));
  a.id = "sq-name-" + id;
  p.name.append(a);
  node.setAttribute("aria-labelledby", a.id);
  p.say.id = "sq-said-" + id;
  if (r.supervisor) {
    p.state.append(el("span", "sq-run-by", "Run by the PM"));
    p.goal.textContent = "Tasks outside every squad, run by the PM.";
    node.append(p.name, p.state, p.goal, p.meta, p.sprint);
  } else {
    p.word = el("span", "badge sq-word");
    p.word.id = "sq-word-" + id;
    p.since = el("span", "sq-since");
    p.state.append(p.word, p.since);
    node.setAttribute("aria-describedby", p.word.id + " " + p.say.id);
    p.acts.setAttribute("role", "group");
    p.acts.setAttribute("aria-label", "Actions for squad " + r.name);
    node.append(p.name, p.state, p.goal, p.say, p.meta, p.sprint, p.acts, p.conf);
  }
  return { node: node, p: p };
}

function update(r, now) {
  var row = rows[r.name] || (rows[r.name] = make(r)), p = row.p, node = row.node;
  var had = document.activeElement && node.contains(document.activeElement);
  fill(p.meta, JSON.stringify([r.needs_you, r.escalations, r.last_active && agoText(r.last_active, now),
                               r.spend && r.spend.cost_usd]), function () { return metaParts(r, now); });
  fill(p.sprint, JSON.stringify(r.sprint || null), function () { return sprintParts(r); });
  if (r.supervisor) return row;
  var goal = r.goal || (r.squad && r.squad.goal) || "";
  if (p.goal.textContent !== (goal || "No goal set")) p.goal.textContent = goal || "No goal set";
  p.goal.classList.toggle("muted", !goal);
  var v = row.view = leadView(r, questionFor(r.name), now);
  node.dataset.state = v.key;
  if (v.rule) node.dataset.act = v.rule; else delete node.dataset.act;
  if (p.word.textContent !== v.word) p.word.textContent = v.word;
  p.word.dataset.tone = v.tone;
  if (v.live) p.word.dataset.live = ""; else delete p.word.dataset.live;
  if (p.since.textContent !== v.since) p.since.textContent = v.since;
  fill(p.say, JSON.stringify(v.sentence), function () { return sayParts(v.sentence); });
  paintActions(r, v, p);
  paintTypeRow(r, p);   // the type's tag by the name, and why it stops a launch
  // A state change took the focused button away: Messages, never the page.
  if (had && (!document.activeElement || document.activeElement === document.body)) {
    var m = node.querySelector(".sq-acts > .sq-btn") || node.querySelector(".sq-name a");
    if (m) m.focus({ preventScroll: true });
  }
  return row;
}

function byName(a, b) {
  if (a.supervisor !== b.supervisor) return a.supervisor ? 1 : -1;
  return a.name < b.name ? -1 : a.name > b.name ? 1 : 0;
}

export function renderSquads() {
  $("goal").hidden = true;
  var list = state.squadRows.slice().sort(byName);
  var any = hasSquads();
  var loaded = state.project !== ALL && state.squadsFor === state.project;
  $("squads-empty").hidden = !loaded || any;
  squadsGrid.hidden = !any;
  var sum = $("squads-summary");
  // Archived rows and their heading are squad-archive.js's: put back after this.
  [].slice.call(squadsGrid.children).forEach(function (n) { if (!n.classList.contains("sq-row") || n.classList.contains("sq-arch-card")) n.remove(); });
  if (!any) {
    Object.keys(rows).forEach(function (n) { rows[n].node.remove(); });
    rows = {};
    sum.textContent = "";
    return;
  }
  var now = Date.now(), seen = {}, prev = null;
  list.forEach(function (r) {
    seen[r.name] = true;
    var node = update(r, now).node;
    // Rows never move: a new one goes in its place by name.
    if (node.parentNode !== squadsGrid) {
      var next = prev ? prev.nextSibling : squadsGrid.firstChild;
      squadsGrid.insertBefore(node, next);
    }
    prev = node;
  });
  Object.keys(rows).forEach(function (n) { if (!seen[n]) { rows[n].node.remove(); delete rows[n]; } });
  var views = list.filter(function (r) { return !r.supervisor; }).map(function (r) {
    var reason = notes(r.name, r.type).find(function (n) { return n.reason; });
    return { name: r.name, key: rows[r.name].view.key, typeReason: reason && reason.reason };
  });
  var text = headSentence(views);
  if (sum.textContent !== text) sum.textContent = text;
}

export function bindSquads() {
  squadSel.addEventListener("change", function () {
    go(routeUrl("board", squadSel.value));
  });
  var ask = $("squads-ask");
  if (ask) ask.addEventListener("click", function () {
    openAsk({ text: "Should part of this project be a squad?", from: ask });
  });
}

feature({ name: "squads", order: 30, bind: bindSquads, ui: { renderSquadPicker: renderSquadPicker, renderSquadRows: renderSquads } });
