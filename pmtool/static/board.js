// PM local board: the header pickers, the lanes, the cards and drag and drop.
import {
  $, ALL, LANES, LANE_LABEL, NO_SPRINT, SPRINT_PREFIX, STATUS_LABEL, SUPERVISOR,
  ago, boardEl, byPriorityThenUpdated, cssEscape, el, findTask, hasSquads,
  needsProject, needsYou, refresh, routeUrl, showNotice, sprintMatch, squadLabel,
  squadRow, state, switchProject, syncUrl, when
} from "/core.js";
import { edit, openDetail } from "/detail.js";
import { badge, needsReason, renderNeedsStrip } from "/needs.js";
import { runChips, runLabel, syncRuns } from "/runs.js";
import { renderSquadPicker, renderSquads } from "/squads.js";

var DRAG_TYPE = "application/x-pm-task";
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
  boardEl.hidden = names.length === 0;
}

export function renderSprintPicker() {
  var wrap = $("sprint-wrap");
  if (!state.sprints.length) { wrap.hidden = true; state.sprint = ALL; return; }
  if (state.sprintFor !== state.project) {
    var active = state.sprints.filter(function (s) { return s.status === "active"; })[0];
    state.sprint = active ? SPRINT_PREFIX + active.name : ALL;
    state.sprintFor = state.project;
  }
  sprintSel.textContent = "";
  sprintSel.append(new Option("All sprints", ALL));
  var names = {};
  state.sprints.forEach(function (s) {
    names[SPRINT_PREFIX + s.name] = true;
    var label = String(s.name) + (s.status && s.status !== "planned" ? " (" + s.status + ")" : "");
    sprintSel.append(new Option(label, SPRINT_PREFIX + s.name));
  });
  sprintSel.append(new Option("No sprint", NO_SPRINT));
  if (state.sprint !== ALL && state.sprint !== NO_SPRINT && !names[state.sprint]) {
    state.sprint = ALL;
  }
  sprintSel.value = state.sprint;
  wrap.hidden = false;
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
  var title = "PM Local Board";
  if (state.view === "squads") title = "Squads · " + title;
  else if (inSquad) title = squadLabel(state.squad) + " · " + title;
  document.title = title;
}

export function render() {
  if (state.dragging) { state.renderQueued = true; return; }
  state.renderQueued = false;
  renderNav();

  var squadsView = state.view === "squads";
  var noProjects = state.ready && !state.projects.length;
  $("squads-view").hidden = !squadsView || noProjects;
  $("needs").hidden = squadsView;
  var missing = !squadsView && !!state.squadMissing;
  $("squad-missing").hidden = !missing;
  if (missing) {
    $("squad-missing-title").textContent = "No squad “" + state.squad + "”";
    $("squad-missing-text").textContent = state.squadMissing;
  }
  boardEl.hidden = squadsView || missing || noProjects;
  if (squadsView || missing || noProjects) renderNeedsStrip(stripEl, [], openDetail);
  if (squadsView) { renderSquads(); return; }
  syncRuns();

  var focusedId = document.activeElement && document.activeElement.dataset
    ? document.activeElement.dataset.id : null;
  var moreFocused = !!document.activeElement && document.activeElement.id === MORE_ID;

  var inSprint = state.tasks.filter(sprintMatch);
  var needs = inSprint.filter(needsYou);
  var shown = state.needsOnly ? needs : inSprint;

  $("needs-count").textContent = String(needs.length);
  $("needs").setAttribute("aria-pressed", state.needsOnly ? "true" : "false");
  if (!missing && !noProjects) renderNeedsStrip(stripEl, needs, openDetail);

  var counts = {};
  var scrolls = laneScrolls();
  var deps = depIndex();
  var lanes = LANES.map(function (l) {
    var key = l[0];
    var items = shown.filter(function (t) { return (t.status || "backlog") === key; })
      .sort(key === "done" ? byUpdatedDesc : byPriorityThenUpdated);
    counts[key] = items.length;
    var lane = el("section", "lane " + key + (items.length ? "" : " is-empty"));
    lane.dataset.status = key;
    lane.setAttribute("aria-label", l[1] + ", " + items.length + " tasks");
    var h = el("h2", null);
    h.append(el("b", null, l[1]), el("span", null, items.length));
    lane.append(h);
    if (!items.length) lane.append(el("div", "lane-empty", "Nothing here"));
    var cut = key === "done" && !doneExpanded && items.length > DONE_SHOWN ? DONE_SHOWN : items.length;
    items.slice(0, cut).forEach(function (t) { lane.append(card(t, deps)); });
    if (key === "done" && items.length > DONE_SHOWN) lane.append(moreButton(items.length - DONE_SHOWN));
    bindLaneDrop(lane);
    return lane;
  });
  boardEl.replaceChildren.apply(boardEl, lanes);
  lanes.forEach(function (lane) { lane.scrollTop = scrolls[lane.dataset.status] || 0; });

  var done = counts.done || 0;
  var parts = [];
  if (shown.length) {
    parts.push((shown.length - done) + " open", done + " done");
    if (counts.blocked) parts.push(counts.blocked + " blocked");
  }
  $("summary").textContent = parts.join(" · ");

  var goalEl = $("goal");
  var proj = state.projects.filter(function (p) { return p.name === state.project; })[0];
  var sprint = state.sprints.filter(function (s) {
    return SPRINT_PREFIX + s.name === state.sprint;
  })[0];
  var row = state.squad !== ALL && state.squad !== SUPERVISOR ? squadRow(state.squad) : null;
  var goalLabel = "Goal: ", goalText = "";
  if (row && row.goal) { goalLabel = "Squad goal: "; goalText = row.goal; }
  else if (sprint && sprint.goal) { goalLabel = "Sprint goal: "; goalText = sprint.goal; }
  else if (proj && proj.goal) goalText = proj.goal;
  goalEl.hidden = !goalText || missing;
  if (goalText) {
    goalEl.replaceChildren(el("b", null, goalLabel), document.createTextNode(String(goalText)));
  }

  if (moreFocused && $(MORE_ID)) $(MORE_ID).focus({ preventScroll: true });
  else if (focusedId) {
    var again = boardEl.querySelector('.card[data-id="' + cssEscape(focusedId) + '"]');
    if (again) again.focus({ preventScroll: true });
  }
}

// ------------------------------------------------------------ lanes

function byUpdatedDesc(a, b) {
  return String(b.updated || "").localeCompare(String(a.updated || ""));
}

// Each lane scrolls on its own; a re-render must not jump it back to the top.
function laneScrolls() {
  var out = {};
  boardEl.querySelectorAll(".lane").forEach(function (l) { out[l.dataset.status] = l.scrollTop; });
  return out;
}

function moreButton(hidden) {
  var b = el("button", "lane-more", doneExpanded ? "Show fewer" : "Show " + hidden + " more");
  b.type = "button";
  b.id = MORE_ID;
  b.setAttribute("aria-expanded", doneExpanded ? "true" : "false");
  b.addEventListener("click", function () {
    doneExpanded = !doneExpanded;
    try { window.sessionStorage.setItem(DONE_KEY, doneExpanded ? "1" : ""); } catch (e) { /* ignore */ }
    render();
  });
  return b;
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

// Keep the lanes inside the window under the sticky top bar.
function trackTopBar() {
  var bar = document.querySelector("header.top");
  if (!bar || !window.ResizeObserver) return;
  new ResizeObserver(function () {
    document.documentElement.style.setProperty("--top-h", Math.ceil(bar.getBoundingClientRect().height) + "px");
  }).observe(bar);
}

function card(t, deps) {
  var c = el("article", "card");
  c.dataset.id = t.id;
  c.dataset.slug = t.slug || "";
  c.tabIndex = 0;
  c.draggable = true;
  c.setAttribute("role", "button");
  c.setAttribute("aria-haspopup", "dialog");
  var you = needsYou(t);
  if (you) c.classList.add("you");
  if (state.pending[t.id]) c.classList.add("saving");

  var head = el("div", "head");
  if (t.priority) head.append(el("span", "pri " + t.priority, t.priority));
  head.append(el("h3", null, t.title || "Untitled task"));
  if (you) head.append(badge(t));
  c.append(head);
  if (t.notes) c.append(el("p", "note", t.notes));
  var runs = runChips(t);
  if (runs) c.append(runs);

  var meta = el("div", "meta");
  if (state.project === ALL && t.project) meta.append(el("span", "proj", t.project));
  if (t.owner) meta.append(el("span", t.owner === "you" ? "owner-you" : null, t.owner));
  if (t.branch && t.branch !== "pm/" + t.slug) meta.append(el("span", null, t.branch));
  var waits = waitsOn(t, deps || depIndex());
  if (waits.length) {
    var blocked = waits.some(function (d) { return d[1] === "blocked"; });
    meta.append(el("span", "waits" + (blocked ? " blocked" : ""), "waits on " + waits.map(function (d) {
      return d[0] + (d[1] === "blocked" ? " (blocked)" : "");
    }).join(", ")));
  }
  if (t.sprint && state.sprint === ALL && state.sprints.length) meta.append(el("span", null, t.sprint));
  if (t.squad && state.squad === ALL && hasSquads()) meta.append(el("span", "squad-tag", t.squad));
  if (t.updated) {
    var u = el("span", null, ago(t.updated));
    u.title = when(t.updated);
    meta.append(u);
  }
  c.append(meta);
  c.setAttribute("aria-label", (t.priority ? t.priority + " " : "") + (t.title || "Untitled task") +
                 ", " + (LANE_LABEL[t.status] || t.status) + ", owner " + t.owner +
                 (you ? ", needs you: " + needsReason(t) : "") + runLabel(t));

  c.addEventListener("click", function () { openDetail(t.id); });
  c.addEventListener("keydown", function (e) {
    if (e.target !== c) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openDetail(t.id); }
  });
  c.addEventListener("dragstart", function (e) {
    state.dragging = t.id;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData(DRAG_TYPE, t.id);
    e.dataTransfer.setData("text/plain", t.title || t.id);
    c.classList.add("dragging");
  });
  c.addEventListener("dragend", function () {
    state.dragging = null;
    c.classList.remove("dragging");
    boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
    if (state.renderQueued) render();
  });
  return c;
}

function hasTaskDrag(e) {
  var types = e.dataTransfer && e.dataTransfer.types;
  return !!types && Array.prototype.indexOf.call(types, DRAG_TYPE) >= 0;
}

function bindLaneDrop(lane) {
  lane.addEventListener("dragover", function (e) {
    if (!hasTaskDrag(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    lane.classList.add("drop");
  });
  lane.addEventListener("dragleave", function (e) {
    if (!lane.contains(e.relatedTarget)) lane.classList.remove("drop");
  });
  lane.addEventListener("drop", function (e) {
    if (!hasTaskDrag(e)) return;
    e.preventDefault();
    lane.classList.remove("drop");
    var id = e.dataTransfer.getData(DRAG_TYPE);
    state.dragging = null;
    if (id && findTask(id)) edit(id, { status: lane.dataset.status });
    else if (state.renderQueued) render();
  });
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
    refresh().catch(function (err) { showNotice("Couldn't load tasks: " + err.message); });
  });
  sprintSel.addEventListener("change", function () {
    state.sprint = sprintSel.value;
    render();
  });
  $("needs").addEventListener("click", function () {
    state.needsOnly = !state.needsOnly;
    render();
  });
}
