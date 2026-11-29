// PM local board: archived tasks (pmtool/archive.py). A done task is archived
// once it has been done longer than its project's period (Settings, or
// `pm project set --archive-after DAYS`; 0 = never). The board loads every
// task (poll.js: the others on each refresh, the archived ones once per
// scope and again only when they change; each says `archived`), so links,
// the command menu, dependency and "found during" links, the relation and
// duplicate pickers still find archived tasks; this module only keeps them
// out of the lanes:
//   - the Done lane ends with one line saying what it leaves out and why,
//     "12 archived", "30 in closed sprints hidden" (a gap between), each with its own
//     Show button. A task both archived and in a closed sprint is counted
//     once, under closed sprints (that's what hides it first); once closed
//     sprints are shown it counts as archived.
//   - "Show" (archived) lasts for the browser tab's session, not persisted,
//     and expands the Done lane (archived tasks sort last, past its cap);
//   - a search gets an "Include archived" checkbox while the box has text
//     and archived tasks are in scope, so an old task can be found;
//   - a closed sprint picked in the Sprint picker shows all of its tasks,
//     archived ones too: that sprint's history was asked for;
//   - the detail sheet shows an "Archived" badge.
// Counts elsewhere (sprint strip, squads, stats, burn-up) count history and
// include archived tasks.
import { $, ALL, SPRINT_PREFIX, el, feature, inClosedSprint, sprintMatch, state, ui } from "/core.js";
import { expandDone } from "/board.js";
import { setShowClosed } from "/closed.js";
import { filters, taskMatches } from "/filter.js";
import { announce } from "/keys.js";
import { metaGap } from "/meta-line.js";

var KEY = "pm-local-board:archived-shown";
var shown = false;     // "Show" in the Done lane's note
var inSearch = false;  // "Include archived" next to the search box
try { shown = window.sessionStorage.getItem(KEY) === "1"; } catch (e) { /* blocked storage */ }

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

function closedSprint(name) {
  for (var i = 0; i < state.sprints.length; i++) {
    if (state.sprints[i].name === name) return state.sprints[i].status === "closed";
  }
  return false;
}

// A closed sprint is picked: its history, archived tasks included.
function closedSprintPicked() {
  return state.sprint.indexOf(SPRINT_PREFIX) === 0 && closedSprint(state.sprint.slice(SPRINT_PREFIX.length));
}

function searching() { return !!String(filters.q || "").trim(); }

// Whether `t` may be in the lanes (board.js) and the "Showing X of Y" count
// (filter.js): not archived, or archived ones are shown here.
export function archiveListed(t) {
  return !t.archived || shown || closedSprintPicked() || (inSearch && searching());
}

// Tasks in the lanes' scope (sprint picker, search and quick filters).
function inScope() { return state.tasks.filter(sprintMatch).filter(taskMatches); }

// What the Done lane leaves out: {archived, closed, archivedShown}.
export function archiveCounts() {
  var out = { archived: 0, closed: 0, archivedShown: 0 };
  if (state.needsOnly) return out; // needs-you never has done tasks
  inScope().forEach(function (t) {
    if (!t.archived) return;
    if (archiveListed(t)) out.archivedShown++;
    else out.archived++;
  });
  if (state.sprint === ALL && !state.showClosed) {
    state.tasks.forEach(function (t) {
      if (t.status === "done" && inClosedSprint(t) && taskMatches(t)) out.closed++;
    });
  }
  return out;
}

// ------------------------------------------------------------ Done lane note

var note = null;
function noteNode() {
  if (note) return note;
  var a = el("span", "archive-part"), aText = el("span", null, ""), aBtn = el("button", "link");
  aBtn.type = "button";
  aBtn.id = "archive-show";
  aBtn.addEventListener("click", function () { setShown(!shown); });
  a.append(aText, " ", aBtn);
  var sep = metaGap();   // a gap, read as ", " (meta-line.js)
  sep.classList.add("archive-sep");
  var c = el("span", "archive-part"), cText = el("span", null, ""), cBtn = el("button", "link", "Show");
  cBtn.type = "button";
  cBtn.id = "archive-closed-show";
  cBtn.setAttribute("aria-label", "Show closed sprints");
  cBtn.addEventListener("click", function () {
    setShowClosed(true);
    // This button is gone now: the archived one, else the header checkbox.
    var next = $("archive-show");
    if (!next || !next.offsetParent) next = $("closed-toggle");
    if (next && next.offsetParent) next.focus();
    announce("Closed sprints shown");
  });
  c.append(cText, " ", cBtn);
  note = el("p", "lane-archived");
  note.id = "archive-note";
  note.append(a, sep, c);
  note.parts = { a: a, aText: aText, aBtn: aBtn, sep: sep, c: c, cText: cText };
  return note;
}

// The Done lane's last child (board.js), or null when nothing is left out.
export function archiveNote() {
  var n = archiveCounts(), hasA = n.archived > 0 || (shown && n.archivedShown > 0);
  if (!hasA && !n.closed) return null;
  var p = noteNode().parts;
  p.a.hidden = !hasA;
  p.c.hidden = !n.closed;
  p.sep.hidden = !hasA || !n.closed;
  if (hasA) {
    var hidden = !shown;
    setText(p.aText, hidden ? n.archived + " archived" : n.archivedShown + " archived shown");
    setText(p.aBtn, hidden ? "Show" : "Hide");
    p.aBtn.setAttribute("aria-label", hidden ? "Show " + plural(n.archived, "archived task", "archived tasks")
                                             : "Hide archived tasks");
    p.aBtn.title = "Done more than " + periodText() + " ago. Nothing is deleted.";
  }
  if (n.closed) setText(p.cText, n.closed + " in closed sprints hidden");
  return note;
}

function periodText() {
  var days = null;
  state.projects.forEach(function (p) { if (p.name === state.project) days = p.archive_after_days; });
  return typeof days === "number" && days > 0 ? plural(days, "day", "days") : "the project's archive period";
}

function setShown(on) {
  var n = archiveCounts().archived;
  shown = on;
  try {
    if (on) window.sessionStorage.setItem(KEY, "1");
    else window.sessionStorage.removeItem(KEY);
  } catch (e) { /* blocked storage: this page only */ }
  // Archived tasks are done longest ago, so they sort last: past the Done
  // lane's "Show N more" cap unless the lane is expanded.
  if (on) expandDone(true);
  ui.render();
  announce(on ? "Showing " + plural(n, "archived task", "archived tasks") : "Archived tasks hidden");
}

// ------------------------------------------------------------ search toggle

var wrap = null;
function searchToggle() {
  if (wrap) return wrap;
  var box = el("input");
  box.type = "checkbox";
  box.id = "archive-search";
  box.addEventListener("change", function () { inSearch = box.checked; ui.render(); });
  wrap = el("label", "archive-filter");
  wrap.id = "archive-search-wrap";
  wrap.htmlFor = "archive-search";
  wrap.hidden = true;
  wrap.append(box, el("span", null, "Include archived"), el("span", "archive-search-count", ""));
  var row = $("filter-row"), at = $("filter-count");
  if (at && at.parentNode === row) row.insertBefore(wrap, at); else row.append(wrap);
  return wrap;
}

function renderSearchToggle() {
  var w = searchToggle(), box = $("archive-search");
  var matches = 0, any = false;
  if (searching() && !shown && !closedSprintPicked()) {
    state.tasks.filter(sprintMatch).forEach(function (t) {
      if (!t.archived) return;
      any = true;
      if (taskMatches(t)) matches++;
    });
  }
  var hide = !any || state.view !== "board";
  if (hide && w.contains(document.activeElement)) $("filter-q").focus({ preventScroll: true });
  w.hidden = hide;
  if (box.checked !== inSearch) box.checked = inSearch;
  setText(w.lastChild, " (" + matches + ")");
  w.title = plural(matches, "archived task matches", "archived tasks match") + " the search";
}

// ------------------------------------------------------------ detail badge

var badge = null;
function renderBadge() {
  var idEl = $("detail-id");
  if (!idEl) return;
  if (!badge) {
    badge = el("p", "archived-badge", "Archived");
    badge.id = "detail-archived";
    idEl.after(badge);
  }
  var t = null;
  for (var i = 0; state.openId && i < state.tasks.length; i++) {
    if (state.tasks[i].id === state.openId) { t = state.tasks[i]; break; }
  }
  var on = !!(t && t.archived);
  badge.hidden = !on;
  badge.title = on ? "Done more than " + periodText() + " ago: hidden from the Done lane. Nothing is deleted." : "";
}

function render() {
  renderSearchToggle();
  renderBadge();
}

function bindArchive() {
  searchToggle();
  renderBadge();
  // The sheet rewrites #detail-id each time it shows a task (detail.js).
  if (window.MutationObserver && $("detail-id")) {
    new MutationObserver(renderBadge).observe($("detail-id"), { childList: true, characterData: true, subtree: true });
  }
}

feature({ name: "archive", order: 340, bind: bindArchive, render: render,
          ui: { archiveListed: archiveListed } });
