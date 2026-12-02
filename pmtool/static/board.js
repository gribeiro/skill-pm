// PM local board: the header pickers, the lanes and the cards (dragging: drag.js).
import {
  $, ALL, LANES, LANE_LABEL, NO_SPRINT, SPRINT_PREFIX, STATUS_LABEL, SUPERVISOR,
  ago, boardEl, byPriorityThenUpdated, el, errorText, feature, hasSquads, isEscalation,
  needsProject, needsYou, refresh, routeUrl, showNotice, sprintMatch, squadLabel,
  squadRow, state, switchProject, syncUrl, ui, when
} from "/core.js";
import { archiveListed, archiveNote } from "/archive.js";
import { closedEmpty, fallbackSprint, renderClosed, sprintListed } from "/closed.js";
import { openDetail } from "/detail.js";
import { bindLaneDrop, dragHandle, selecting } from "/drag.js";
import { taskMatches } from "/filter.js";
import { moveButton } from "/keys.js";
import { labelChips } from "/labels.js";
import { badge, escalationBadge, needsReason, reasonKey, renderNeedsStrip } from "/needs.js";
import { notifyBoard, syncChildren } from "/reconcile.js";
import { runChips, runKey, runLabel, syncRuns } from "/runs.js";
import { renderSquadPicker, renderSquads } from "/squads.js";
import { sprintText } from "/sprint-label.js";
import { boardLayout, laneOrder } from "/display.js";

var DONE_SHOWN = 10, DONE_KEY = "pm-local-board:done-expanded", MORE_ID = "done-more";
// "Show N more" on the Done lane lasts for the browser session.
var doneExpanded = false;
try { doneExpanded = window.sessionStorage.getItem(DONE_KEY) === "1"; } catch (e) { /* ignore */ }
var projSel = $("project"), sprintSel = $("sprint"), stripEl = $("needs-strip");

// ------------------------------------------------------------ pickers

export function renderProjectPicker() {
  var names = state.projects.map(function (p) { return p.name; });
  projSel.textContent = "";
  if (names.length !== 1 && !needsProject()) projSel.append(new Option("All projects", ALL));
  names.forEach(function (n) { projSel.append(new Option(n, n)); });
  projSel.value = state.project;
  projSel.disabled = names.length === 0;
  $("empty").hidden = names.length > 0;
  projectsKnown = true;
  showView(); // never boardEl.hidden itself: a quiet poll calls this on /squads
}

export function renderSprintPicker() {
  var wrap = $("sprint-wrap");
  if (!state.sprints.length) { wrap.hidden = true; state.sprint = ALL; renderClosed(); return; }
  if (state.sprintFor !== state.project) {
    state.sprint = fallbackSprint();
    state.sprintFor = state.project;
  }
  sprintSel.textContent = "";
  sprintSel.append(new Option("All sprints", ALL));
  var names = {};
  // Closed sprints only with "Show closed" on (closed.js).
  state.sprints.filter(sprintListed).forEach(function (s) {
    names[SPRINT_PREFIX + s.name] = true;
    var label = sprintText(s.name) + (s.status && s.status !== "planned" ? " (" + s.status + ")" : "");
    sprintSel.append(new Option(label, SPRINT_PREFIX + s.name));
  });
  sprintSel.append(new Option("No sprint", NO_SPRINT));
  if (state.sprint !== ALL && state.sprint !== NO_SPRINT && !names[state.sprint]) {
    var gone = state.sprint.slice(SPRINT_PREFIX.length);
    // A saved view that picks a deleted sprint shows it as such (sprint-gone.js).
    if (ui.keepMissingSprint && ui.keepMissingSprint(gone)) sprintSel.append(new Option(sprintText(gone) + " (deleted)", state.sprint));
    else state.sprint = fallbackSprint(); // e.g. a closed sprint, now hidden
  }
  sprintSel.value = state.sprint;
  wrap.hidden = false;
  renderClosed();
}

// ------------------------------------------------------------ board

function renderNav() {
  $("nav-board").setAttribute("aria-current", state.view === "board" && state.squad === ALL ? "page" : "false");
  $("nav-squads").setAttribute("aria-current", state.view === "squads" ? "page" : "false");
  ["nav-board", "nav-squads"].forEach(function (id) {
    var a = $(id);
    var view = id === "nav-squads" ? "squads" : "board";
    a.href = routeUrl(view, ALL);
  });
  var crumb = $("crumb");
  var inSquad = state.view === "board" && state.squad !== ALL;
  crumb.hidden = !inSquad;
  if (inSquad) {
    crumb.querySelector("a").href = routeUrl("squads", ALL);
    $("crumb-name").textContent = squadLabel(state.squad);
    var row = squadRow(state.squad);
    var st = $("crumb-status");
    var status = row && row.status;
    st.hidden = !status;
    st.textContent = status ? (STATUS_LABEL[status] || status) : "";
    st.dataset.status = status || "";
  }
  var title = "SkillPM";
  if (state.view === "squads") title = "Squads · " + title;
  else if (inSquad) title = squadLabel(state.squad) + " · " + title;
  document.title = title;
}

// The one place that decides which of the board and the Squads list shows
// (squads-list-board-on-top): render() and renderProjectPicker() call it, and
// nothing else sets #board's or #squads-view's hidden attribute. Other pages
// hide #board with their html.view-* class (so does /squads, 530-squads-header.css).
var projectsKnown = false;
export function showView() {
  var squadsView = state.view === "squads";
  var noProjects = (state.ready || projectsKnown) && !state.projects.length;
  var missing = !squadsView && !!state.squadMissing;
  // Only closed sprints' tasks (all hidden): say so instead of empty lanes.
  var onlyClosed = !squadsView && !missing && !noProjects && closedEmpty();
  $("squads-view").hidden = !squadsView || noProjects;
  $("needs").hidden = squadsView;
  $("squad-missing").hidden = !missing;
  boardEl.hidden = squadsView || missing || noProjects || onlyClosed;
  // It targets a lane: only on the board view.
  $("skip-board").hidden = boardEl.hidden || state.view !== "board";
  return { squadsView: squadsView, noProjects: noProjects, missing: missing, onlyClosed: onlyClosed };
}

export function render() {
  var v = showView(), squadsView = v.squadsView, noProjects = v.noProjects, missing = v.missing;
  renderNav();
  // A drag defers the lanes (drag.js renders at its end), never the view:
  // a route change during a drag still swaps the board for the Squads list.
  if (state.dragging && state.view === "board") { state.renderQueued = true; return; }
  state.renderQueued = false;
  if (missing) {
    $("squad-missing-title").textContent = "No squad “" + state.squad + "”";
    $("squad-missing-text").textContent = state.squadMissing;
  }
  renderClosed(v.onlyClosed);
  if (squadsView || missing || noProjects) renderNeedsStrip(stripEl, [], openDetail);
  ui.renderSprint(state.tasks.filter(sprintMatch), squadsView || missing || noProjects);
  if (squadsView) { renderSquads(); return; }
  syncRuns();

  var moreFocused = !!document.activeElement && document.activeElement.id === MORE_ID;

  // Search and quick filters (filter.js) narrow the lanes and the strip.
  var inSprint = state.tasks.filter(sprintMatch).filter(taskMatches);
  var needs = inSprint.filter(needsYou);
  // Archived done tasks (archive.js) stay out unless shown.
  var shown = state.needsOnly ? needs : inSprint.filter(archiveListed);

  $("needs-count").textContent = String(needs.length);
  $("needs").setAttribute("aria-pressed", state.needsOnly ? "true" : "false");
  if (!missing && !noProjects) renderNeedsStrip(stripEl, needs, openDetail);

  var changed = false, cache = {}, archNote = archiveNote();
  var deps = depIndex();
  // Display options (display.js): #board's children are the five lanes, or
  // swimlane rows of them (`g` names the row; null for the plain lanes), and
  // laneOrder() is null for the default order.
  var out = boardLayout(shown, function (tasks, g) {
    return LANES.map(function (l) {
      var key = l[0], cutOk = key === "done" && g === null;
      var items = tasks.filter(function (t) { return (t.status || "backlog") === key; })
        .sort(laneOrder(key) || (key === "done" ? byUpdatedDesc : byPriorityThenUpdated));
      var L = laneShell(l, g);
      L.lane.classList.toggle("is-empty", !items.length);
      if (L.count.textContent !== String(items.length)) {
        L.count.textContent = String(items.length);
        L.unit.textContent = items.length === 1 ? " task" : " tasks";
        changed = true;
      }
      var want = [L.h];
      if (!items.length) want.push(L.empty);
      var cut = cutOk && !doneExpanded && items.length > DONE_SHOWN ? DONE_SHOWN : items.length;
      items.slice(0, cut).forEach(function (t) { want.push(cardNode(t, deps, cache)); });
      if (cutOk && items.length > DONE_SHOWN) want.push(moreButton(items.length - DONE_SHOWN));
      // What the Done lane leaves out: in the first Done lane only.
      if (key === "done" && archNote) { want.push(archNote); archNote = null; }
      changed = syncChildren(L.lane, want) || changed;
      return L.lane;
    });
  });
  cards = cache;
  // The lanes stay (and keep their scroll positions); a first render inserts
  // them, which notifies #board's observers by itself.
  if (!syncChildren(boardEl, out.nodes) && (changed || out.changed)) notifyBoard();

  // The sprint and project goals are in the sprint strip (sprint.js).
  var goalEl = $("goal");
  var row = state.squad !== ALL && state.squad !== SUPERVISOR ? squadRow(state.squad) : null;
  var goalText = row && row.goal ? row.goal : "";
  goalEl.hidden = !goalText || missing;
  if (goalText) {
    // The squad's page head sentence (css/820-page-head.css), as on its card.
    if (goalEl.textContent !== String(goalText)) goalEl.textContent = String(goalText);
  }

  // Focus on a card title or Move button is put back by keys.js.
  if (moreFocused && $(MORE_ID)) $(MORE_ID).focus({ preventScroll: true });
}

// ------------------------------------------------------------ lanes

function byUpdatedDesc(a, b) {
  return String(b.updated || "").localeCompare(String(a.updated || ""));
}

// One section per lane, kept across renders: a named region (its heading:
// name and count); tabindex -1 so the skip link (keys.js) can focus an empty
// lane. Each lane scrolls on its own, so keeping the node keeps its scroll.
// A swimlane row (display.js) has its own five, under key `g`.
var shells = {}, laneSeq = 0;
function laneShell(l, g) {
  var status = l[0], key = g === null ? status : g + "\n" + status;
  if (shells[key]) return shells[key];
  var lane = el("section", "lane " + status);
  lane.dataset.status = status;
  lane.tabIndex = -1;
  var h = el("h2", null), count = el("span", null, ""), unit = el("span", "sr-only", "");
  h.id = "lane-" + status + (g === null ? "" : "-" + (++laneSeq));
  h.append(el("b", null, l[1]), count, unit);
  lane.setAttribute("role", "region");
  lane.setAttribute("aria-labelledby", h.id);
  bindLaneDrop(lane);
  shells[key] = { lane: lane, h: h, count: count, unit: unit, empty: el("div", "lane-empty", "Nothing here") };
  return shells[key];
}

// Expand (or collapse) the Done lane, as its "Show N more" button does:
// archive.js expands it when archived tasks are shown, as they sort last.
export function expandDone(on) {
  if (doneExpanded === on) return;
  doneExpanded = on;
  try { window.sessionStorage.setItem(DONE_KEY, on ? "1" : ""); } catch (e) { /* ignore */ }
}

var more = null;
function moreButton(hidden) {
  if (!more) {
    more = el("button", "lane-more");
    more.type = "button";
    more.id = MORE_ID;
    more.addEventListener("click", function () {
      expandDone(!doneExpanded);
      render();
    });
  }
  var text = doneExpanded ? "Show fewer" : "Show " + hidden + " more";
  if (more.textContent !== text) more.textContent = text;
  more.setAttribute("aria-expanded", doneExpanded ? "true" : "false");
  return more;
}

// ------------------------------------------------------------ cards

// task id -> {key, node} of the cards on the board. A card is rebuilt only
// when its key changes: everything it shows, including what comes from
// elsewhere (run chips, the needs-you reason, the "waits on" line from other
// tasks' statuses, the board scope). The "ago" label is moved by tickAgo(),
// a running chip's elapsed time (and its copy in the description) by tickRuns().
var cards = {};

function cardNode(t, deps, cache) {
  var waits = waitsOn(t, deps);
  var key = JSON.stringify([
    t.updated, t.title, t.priority, t.notes, t.owner, t.branch, t.slug, t.status,
    t.project, t.sprint, t.squad, t.labels, !!state.pending[t.id], needsYou(t), needsReason(t),
    reasonKey(t), isEscalation(t), runKey(t), waits, state.project === ALL,
    state.sprint === ALL && !!state.sprints.length, state.squad === ALL && hasSquads()
  ]);
  var c = cards[t.id];
  if (!c || c.key !== key) c = { key: key, node: card(t, waits) };
  cache[t.id] = c;
  return c.node;
}

// project + slug -> status, for the "waits on" line.
function depIndex() {
  var out = {};
  state.tasks.forEach(function (t) { out[t.project + "\n" + t.slug] = t.status; });
  return out;
}

// Unfinished dependencies of `t`: [[slug, status]]. A dependency the page
// doesn't have (e.g. outside the squad filter) counts as unfinished.
function waitsOn(t, deps) {
  if (!Array.isArray(t.depends_on) || t.status === "done") return [];
  return t.depends_on.map(function (d) { return [d, deps[t.project + "\n" + d]]; })
    .filter(function (d) { return d[1] !== "done"; });
}

// Keep the lanes (and the Activity rail, app.css) inside the window under
// the sticky top bar: its whole height, with the filter row, wrapped rows
// and a notice.
function trackTopBar() {
  var bar = document.querySelector("header.top");
  if (!bar || !window.ResizeObserver) return;
  new ResizeObserver(function () {
    document.documentElement.style.setProperty("--top-h", Math.ceil(bar.getBoundingClientRect().height) + "px");
  }).observe(bar);
}

// Ids for the title and description of each card, unique per page.
var cardSeq = 0;

// An <article> whose title is a real button inside its <h3> (so screen
// readers list each title as a heading); the button's name is the title,
// and priority, lane, owner and runs are its description. Only one card's
// title and Move button are in the Tab order at a time (keys.js).
function card(t, waits) {
  var c = el("article", "card");
  c.dataset.id = t.id;
  c.dataset.slug = t.slug || "";
  var you = needsYou(t);
  if (you) c.classList.add("you");
  if (state.pending[t.id]) c.classList.add("saving");

  var n = ++cardSeq;
  var title = el("button", "card-title", t.title || "Untitled task");
  title.type = "button";
  title.id = "card-t" + n;
  title.tabIndex = -1;
  title.dataset.id = t.id;
  title.setAttribute("aria-haspopup", "dialog");
  title.setAttribute("aria-keyshortcuts", "Enter Shift+ArrowLeft Shift+ArrowRight S P A Shift+F10");
  title.setAttribute("aria-describedby", "card-d" + n);
  c.setAttribute("aria-labelledby", title.id);
  var h3 = el("h3", null);
  h3.append(title);
  var head = el("div", "head");
  if (t.priority) head.append(el("span", "pri " + t.priority, t.priority));
  head.append(h3);
  var esc = you ? null : escalationBadge(t);
  if (you) head.append(badge(t));
  else if (esc) head.append(esc);
  c.append(head);
  if (t.notes) c.append(el("p", "note", t.notes));
  var runs = runChips(t);
  if (runs) c.append(runs);

  var meta = el("div", "meta");
  if (state.project === ALL && t.project) meta.append(el("span", "proj", t.project));
  if (t.owner) meta.append(el("span", t.owner === "you" ? "owner-you" : null, t.owner));
  var lc = labelChips(t); if (lc) meta.append(lc);
  if (t.branch && t.branch !== "pm/" + t.slug) meta.append(el("span", null, t.branch));
  if (waits.length) {
    var blocked = waits.some(function (d) { return d[1] === "blocked"; });
    meta.append(el("span", "waits" + (blocked ? " blocked" : ""), "waits on " + waits.map(function (d) {
      return d[0] + (d[1] === "blocked" ? " (blocked)" : "");
    }).join(", ")));
  }
  if (t.sprint && state.sprint === ALL && state.sprints.length) meta.append(el("span", "sprint-tag", sprintText(t.sprint)));
  if (t.squad && state.squad === ALL && hasSquads()) meta.append(el("span", "squad-tag", t.squad));
  if (t.updated) {
    var u = el("span", null, ago(t.updated));
    u.dataset.ts = t.updated; // tickAgo() (reconcile.js) keeps it current
    u.title = when(t.updated);
    meta.append(u);
  }
  meta.append(dragHandle(t, c), moveButton(t));
  // Hidden, but still read as the title button's description.
  var desc = el("span", null, (t.priority ? t.priority + ", " : "") + (LANE_LABEL[t.status] || t.status) +
                ", owner " + t.owner + (you ? ", needs you: " + needsReason(t) : esc ? ", " + esc.title.toLowerCase() : ""));
  desc.append(runLabel(t));
  desc.id = "card-d" + n;
  desc.hidden = true;
  c.append(meta, desc);

  // The title button (click, Enter, Space) and a click anywhere else on the
  // card that isn't another control (or the grip) open the sheet, unless the
  // click ends a text selection in the card.
  c.addEventListener("click", function (e) {
    var ctl = e.target.closest ? e.target.closest("a, button, input, select, textarea, .drag-handle") : null;
    if (ctl && ctl !== title) return;
    if (selecting(c, e)) return;
    openDetail(t.id);
  });
  return c;
}

// ------------------------------------------------------------ wiring

export function bindBoard() {
  trackTopBar();
  projSel.addEventListener("change", function () {
    switchProject(projSel.value, true);
    state.squad = ALL; // squads belong to one project
    syncUrl();
    renderSquadPicker();
    render();
    refresh().catch(function (err) { showNotice(errorText("Couldn't load tasks: ", err)); });
  });
  // Every feature's render hook, not only the board's (bulk-edit.js keys
  // its selection to the sprint it last rendered).
  sprintSel.addEventListener("change", function () {
    state.sprint = sprintSel.value;
    ui.render();
  });
  $("needs").addEventListener("click", function () {
    state.needsOnly = !state.needsOnly;
    ui.render();
  });
}

feature({ name: "board", order: 10, bind: bindBoard, render: render,
          ui: { renderProjectPicker: renderProjectPicker, renderSprintPicker: renderSprintPicker } });
