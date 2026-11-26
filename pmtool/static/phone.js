// PM local board: the phone layout (at most 640 px wide). Every behaviour is
// gated on PHONE (matchMedia) and every element it adds is hidden outside it,
// so wider screens are unchanged. At phone width:
//   - a sticky lane bar under the header row: each lane's name and count;
//     tapping one scrolls the board to it, and swiping moves the marker;
//   - the board opens on In progress (or the first non-empty lane through
//     Done, else Backlog) on first load and on a project, sprint or squad
//     change, never on a poll re-render;
//   - a "Filters" disclosure folds the project, squad and sprint pickers and
//     the search row (app.css shows them while header.top has .filters-open);
//   - the sprint strip is one line until tapped;
//   - the needs-you strip shows its first NEEDS_SHOWN rows, then "Show all N".
// It needs no hooks in other modules: like filter.js, it watches #board and
// #needs-strip with MutationObservers. app.js calls bindPhone() once.
import { $, ALL, LANES, SPRINT_PREFIX, boardEl, cssEscape, el, state } from "/core.js";
import { filters } from "/filter.js";

export var PHONE_QUERY = "(max-width: 640px)";
export var SHORT_LABEL = { backlog: "Backlog", in_progress: "Doing", review: "Review",
                           blocked: "Blocked", done: "Done" };
// Lanes tried for the initial lane, in order; Backlog when all are empty.
export var INITIAL_ORDER = ["in_progress", "review", "blocked", "done"];
export var NEEDS_SHOWN = 3;
var SVG = "http://www.w3.org/2000/svg";

var mq = window.matchMedia ? window.matchMedia(PHONE_QUERY) : null;
var head = document.querySelector("header.top");
var strip = $("sprint-strip"), needsStrip = $("needs-strip");
var laneBar, filtersBtn, filtersCount, sprintBtn, needsMore, feedIcon;
var tabs = {};            // status -> lane bar button
var current = null;       // status of the lane in view
var jumping = null;       // a tap's smooth scroll is running
var jumpTimer = null;
var touching = false;
var applied = null;       // {key, gen, project, squad} the initial lane was chosen for
var emptyGen = null, emptyTasks = null; // an empty task list seen for this gen
var sprintOpen = false, needsOpen = false, moreFocused = false;

function phone() { return !!mq && mq.matches; }

// The first non-empty lane of INITIAL_ORDER, else Backlog. counts: status -> n.
export function initialLane(counts) {
  for (var i = 0; i < INITIAL_ORDER.length; i++) {
    if (counts[INITIAL_ORDER[i]] > 0) return INITIAL_ORDER[i];
  }
  return "backlog";
}

function icon(paths) {
  var s = document.createElementNS(SVG, "svg");
  s.setAttribute("viewBox", "0 0 16 16");
  s.setAttribute("width", "16");
  s.setAttribute("height", "16");
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("focusable", "false");
  paths.forEach(function (d) {
    var p = document.createElementNS(SVG, "path");
    p.setAttribute("d", d);
    s.append(p);
  });
  return s;
}

// ------------------------------------------------------------ lanes

function laneEls() { return boardEl.querySelectorAll(":scope > .lane"); }

function laneEl(status) {
  return boardEl.querySelector(':scope > .lane[data-status="' + cssEscape(status) + '"]');
}

function laneCounts() {
  var out = {};
  laneEls().forEach(function (l) {
    var n = l.querySelector("h2 span");
    out[l.dataset.status] = n ? Number(n.textContent) || 0 : 0;
  });
  return out;
}

// The lane whose left edge is nearest the board's.
function laneInView() {
  var left = boardEl.getBoundingClientRect().left, best = null, gap = Infinity;
  laneEls().forEach(function (l) {
    var d = Math.abs(l.getBoundingClientRect().left - left);
    if (d < gap) { gap = d; best = l; }
  });
  return best ? best.dataset.status : null;
}

function mark(status) {
  current = status;
  Object.keys(tabs).forEach(function (k) {
    if (k === status) tabs[k].setAttribute("aria-current", "true");
    else tabs[k].removeAttribute("aria-current");
  });
}

function scrollToLane(status, smooth) {
  var lane = laneEl(status);
  mark(status);
  if (!lane) return;
  var left = boardEl.scrollLeft + lane.getBoundingClientRect().left - boardEl.getBoundingClientRect().left;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (smooth && !reduce && Math.abs(left - boardEl.scrollLeft) > 1) {
    jumping = status;
    clearTimeout(jumpTimer);
    jumpTimer = setTimeout(endJump, 900);
    boardEl.scrollTo({ left: left, behavior: "smooth" });
  } else {
    boardEl.scrollLeft = left;
  }
}

function endJump() {
  clearTimeout(jumpTimer);
  jumping = null;
  if (phone()) mark(laneInView() || current);
}

function onScroll() {
  if (!phone() || jumping) return;
  var s = laneInView();
  if (s && s !== current) mark(s);
}

function onTab(e) {
  var b = e.target.closest ? e.target.closest(".lane-tab") : null;
  if (!b) return;
  scrollToLane(b.dataset.status, true);
  // The lanes may sit below a long needs-you list: bring their top up.
  var top = boardEl.getBoundingClientRect().top;
  if (top > window.innerHeight * 0.6) {
    window.scrollBy({ top: top - head.getBoundingClientRect().bottom - 8 });
  }
}

function buildLaneBar() {
  laneBar = el("div", "lane-bar");
  laneBar.id = "lane-bar";
  laneBar.setAttribute("role", "group");
  laneBar.setAttribute("aria-label", "Lanes");
  laneBar.hidden = true;
  LANES.forEach(function (l) {
    var b = el("button", "lane-tab " + l[0]);
    b.type = "button";
    b.dataset.status = l[0];
    b.append(el("span", "lane-tab-name", SHORT_LABEL[l[0]] || l[1]), el("span", "lane-tab-count", "0"));
    tabs[l[0]] = b;
    laneBar.append(b);
  });
  laneBar.addEventListener("click", onTab);
  head.append(laneBar);
}

function renderLaneBar(counts) {
  LANES.forEach(function (l) {
    var b = tabs[l[0]], n = counts[l[0]] || 0;
    var c = b.querySelector(".lane-tab-count");
    if (c.textContent !== String(n)) c.textContent = String(n);
    b.setAttribute("aria-label", l[1] + ", " + n + (n === 1 ? " task" : " tasks"));
  });
}

function keyNow() { return [state.project, state.squad, state.sprint].join("\n"); }

// True when the initial lane should be (re)chosen on this render: on first
// load, and once the tasks of a new project, squad or sprint are in. A
// project or squad change bumps state.gen and empties the task list before
// refetching (core.js); squadsFor is set once a project's data is in.
function initialDue() {
  if (applied && applied.key === keyNow()) return false;
  // Only the sprint changed: the tasks are already here.
  if (applied && applied.gen === state.gen && applied.project === state.project &&
      applied.squad === state.squad) return true;
  if (state.squadsFor !== state.project) return false; // not fetched yet
  if (applied && applied.gen === state.gen) return false; // the refetch is still to come
  if (state.tasks.length) return true;
  // Empty: the render just before a refetch, or an empty board. Wait for
  // the next task list of this gen.
  if (emptyGen !== state.gen) { emptyGen = state.gen; emptyTasks = state.tasks; return false; }
  return state.tasks !== emptyTasks;
}

function afterBoard() {
  var on = phone() && !boardEl.hidden && state.view === "board" && laneEls().length > 0;
  laneBar.hidden = !on;
  renderFiltersButton();
  if (!on) return;
  var counts = laneCounts();
  renderLaneBar(counts);
  if (initialDue()) {
    applied = { key: keyNow(), gen: state.gen, project: state.project, squad: state.squad };
    scrollToLane(initialLane(counts), false);
  } else if (!current) {
    scrollToLane(initialLane(counts), false);
  } else if (!jumping && !touching && laneInView() !== current) {
    scrollToLane(current, false); // a re-render must not move the user
  } else {
    mark(current);
  }
}

// ------------------------------------------------------------ filters

function defaultSprint() {
  var active = state.sprints.filter(function (s) { return s.status === "active"; })[0];
  return active ? SPRINT_PREFIX + active.name : ALL;
}

// How many filters or non-default picks the Filters button stands for.
export function activeFilterCount(f, squad, sprint, sprintDefault) {
  var n = (f.q.trim() ? 1 : 0) + f.pri.length + f.owner.length;
  if (squad !== ALL) n++;
  if (sprint !== sprintDefault) n++;
  return n;
}

function renderFiltersButton() {
  filtersBtn.hidden = !phone();
  var n = phone() ? activeFilterCount(filters, state.squad,
    state.sprints.length ? state.sprint : ALL, state.sprints.length ? defaultSprint() : ALL) : 0;
  filtersCount.hidden = !n;
  filtersCount.textContent = n ? String(n) : "";
  filtersBtn.setAttribute("aria-label", n ? "Filters, " + n + " active" : "Filters");
}

function setFiltersOpen(open) {
  head.classList.toggle("filters-open", open);
  filtersBtn.setAttribute("aria-expanded", open ? "true" : "false");
}

function buildFiltersButton() {
  filtersBtn = el("button", "toggle filters-toggle");
  filtersBtn.type = "button";
  filtersBtn.id = "filters-toggle";
  filtersBtn.hidden = true;
  filtersBtn.setAttribute("aria-expanded", "false");
  filtersBtn.setAttribute("aria-controls", "project squad sprint filter-row");
  filtersCount = el("span", "count");
  filtersCount.hidden = true;
  filtersBtn.append(icon(["M1.5 2.5h13l-5 6v5l-3 1.5v-6.5z"]), el("span", "filters-label", "Filters"), filtersCount);
  // The Activity button keeps its text as its name; the phone shows an icon.
  feedIcon = icon(["M1.5 8h3l2-5 3 10 2-5h3"]);
  feedIcon.setAttribute("hidden", ""); // an SVG element has no .hidden
  $("activity-toggle").prepend(feedIcon);
  filtersBtn.addEventListener("click", function () {
    setFiltersOpen(filtersBtn.getAttribute("aria-expanded") !== "true");
  });
  $("activity-toggle").before(filtersBtn);
}

// ------------------------------------------------------------ strips

function renderSprintStrip() {
  var on = phone();
  sprintBtn.hidden = !on;
  strip.classList.toggle("compact", on && !sprintOpen);
  sprintBtn.setAttribute("aria-expanded", on && sprintOpen ? "true" : "false");
}

function buildSprintButton() {
  sprintBtn = el("button", "sprint-toggle");
  sprintBtn.type = "button";
  sprintBtn.id = "sprint-toggle";
  sprintBtn.hidden = true;
  sprintBtn.setAttribute("aria-controls", "sprint-strip");
  sprintBtn.setAttribute("aria-label", "Sprint details");
  sprintBtn.append(icon(["M4 6l4 4 4-4"]));
  sprintBtn.addEventListener("click", function () {
    sprintOpen = !sprintOpen;
    renderSprintStrip();
  });
  strip.append(sprintBtn);
}

function renderNeedsCap() {
  var list = needsStrip.querySelector(".needs-list");
  var n = list ? list.children.length : 0;
  var cap = phone() && n > NEEDS_SHOWN;
  needsStrip.classList.toggle("capped", cap && !needsOpen);
  if (!cap) { if (needsMore.isConnected) needsMore.remove(); return; }
  var text = needsOpen ? "Show fewer" : "Show all " + n;
  if (needsMore.textContent !== text) needsMore.textContent = text;
  needsMore.setAttribute("aria-expanded", needsOpen ? "true" : "false");
  if (needsMore.parentNode !== needsStrip || needsStrip.lastChild !== needsMore) {
    var refocus = moreFocused && (!document.activeElement || document.activeElement === document.body);
    needsStrip.append(needsMore);
    if (refocus) needsMore.focus({ preventScroll: true });
  }
}

function buildNeedsMore() {
  needsMore = el("button", "needs-more");
  needsMore.type = "button";
  needsMore.addEventListener("focus", function () { moreFocused = true; });
  needsMore.addEventListener("blur", function () { moreFocused = false; });
  needsMore.addEventListener("click", function () {
    needsOpen = !needsOpen;
    renderNeedsCap();
  });
}

// ------------------------------------------------------------ wiring

function sync() {
  if (!phone()) setFiltersOpen(false);
  feedIcon.toggleAttribute("hidden", !phone());
  renderSprintStrip();
  renderNeedsCap();
  afterBoard();
}

export function bindPhone() {
  if (!mq || !head) return;
  buildLaneBar();
  buildFiltersButton();
  buildSprintButton();
  buildNeedsMore();
  if (window.MutationObserver) {
    new MutationObserver(afterBoard).observe(boardEl, { childList: true, attributes: true, attributeFilter: ["hidden"] });
    new MutationObserver(renderNeedsCap).observe(needsStrip, { childList: true });
  }
  boardEl.addEventListener("scroll", onScroll, { passive: true });
  boardEl.addEventListener("scrollend", endJump);
  boardEl.addEventListener("touchstart", function () { touching = true; jumping = null; }, { passive: true });
  boardEl.addEventListener("touchend", function () { touching = false; }, { passive: true });
  boardEl.addEventListener("touchcancel", function () { touching = false; }, { passive: true });
  if (mq.addEventListener) mq.addEventListener("change", sync);
  else if (mq.addListener) mq.addListener(sync);
  sync();
}
