// PM local board: hiding closed sprints. Off by default: the Sprint picker
// lists only active and planned sprints, and "All sprints" leaves out the
// tasks of closed ones (sprintMatch in state.js reads state.showClosed). The
// "Show closed" checkbox next to the picker turns that off; the choice is
// the global pref "board.show-closed" (prefs.js: the same in every browser,
// cached for the first render). The sprint strip
// says how many sprints are hidden, and when nothing else is left to show
// the board says so (#closed-empty) instead of showing five empty lanes.
// Under All projects (no Sprint picker) the same: poll.js loads every
// project's sprints (state.allSprints) and the checkbox shows on its own.
// Not a filter: the phone's Filters count leaves it out (the Done lane's
// note says what it hides; board-closed-leftovers).
// Display only: the API still returns every sprint and task.
import { $, ALL, SPRINT_PREFIX, closedSprints, feature, inClosedSprint, state, ui } from "/core.js";
import { getPref, onPref, setPref } from "/prefs.js";

export var SHOW_CLOSED = "board.show-closed";

// Read before the first render (app.js imports this before polling starts).
state.showClosed = getPref(SHOW_CLOSED, false) === true;

// The project's closed sprints by name (the Sprint picker's).
function closedNames() {
  var out = {};
  state.sprints.forEach(function (s) { if (s.status === "closed") out[s.name] = true; });
  return out;
}

function closedCount() { return closedSprints().length; }

// Whether the Sprint picker lists `s`: closed ones only with "Show closed"
// on, or when it is the one picked (a saved view, a URL or the command menu
// chose it): it stays listed and picked instead of quietly becoming
// another sprint.
export function sprintListed(s) {
  return state.showClosed || s.status !== "closed" || state.sprint === SPRINT_PREFIX + s.name;
}

// The picker's pick when the selected sprint is gone or hidden.
export function fallbackSprint() {
  var active = state.sprints.filter(function (s) { return s.status === "active"; })[0];
  return active ? SPRINT_PREFIX + active.name : ALL;
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

// True when "All sprints" has nothing to show only because closed sprints
// are hidden: the board shows #closed-empty in place of the lanes.
export function closedEmpty() {
  if (state.showClosed || state.sprint !== ALL || !closedCount()) return false;
  var hidden = 0;
  for (var i = 0; i < state.tasks.length; i++) {
    var t = state.tasks[i];
    if (!inClosedSprint(t)) return false; // a task is still shown
    hidden++;
  }
  return hidden > 0;
}

function pickedClosed() {
  return state.sprint.indexOf(SPRINT_PREFIX) === 0 && !!closedNames()[state.sprint.slice(SPRINT_PREFIX.length)];
}

function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

// The checkbox and the strip's "N closed sprints hidden" line; with
// `empty` (from board.js's render: closedEmpty() on a shown board), the
// empty state too. The sprint picker calls it without, after its options.
export function renderClosed(empty) {
  var n = closedCount();
  var wrap = $("closed-wrap"), box = $("closed-toggle");
  // Next to the Sprint picker; under All projects (no picker) on its own.
  wrap.hidden = !n || (state.sprints.length > 0 && $("sprint-wrap").hidden);
  if (box.checked !== state.showClosed) box.checked = state.showClosed;
  var hiddenText = n ? plural(n, "closed sprint", "closed sprints") + " hidden" : "";
  wrap.title = n && !state.showClosed ? hiddenText : "";
  setText($("closed-count"), n && !state.showClosed ? " (" + n + " hidden)" : "");
  // Not while a closed sprint is picked (a view or link chose it): it shows.
  $("closed-note").hidden = !n || state.showClosed || pickedClosed();
  setText($("closed-note-text"), state.showClosed ? "" : hiddenText);

  if (empty === undefined) return;
  var box2 = $("closed-empty");
  box2.hidden = !empty;
  if (!empty) return;
  var open = (state.sprints.length ? state.sprints : state.allSprints).length - n;
  setText($("closed-empty-title"), open ? "Nothing in the open sprints" : "Every sprint is closed");
  setText($("closed-empty-text"), "The " + plural(state.tasks.length, "task", "tasks") + " here " +
          (state.tasks.length === 1 ? "is" : "are") + " in " + plural(n, "closed sprint", "closed sprints") +
          ", which " + (n === 1 ? "is" : "are") + " hidden. Nothing was deleted.");
}

// Also archive.js (the Done lane note's Show). `fromPref`: another browser
// or tab changed it, so there is nothing to save.
export function setShowClosed(on, fromPref) {
  on = !!on;
  state.showClosed = on;
  if (!fromPref) setPref(SHOW_CLOSED, on);
  // Hiding the selected closed sprint: back to the active one, else all.
  if (!on && pickedClosed()) {
    state.sprint = fallbackSprint();
  }
  ui.renderSprintPicker();
  ui.render();
}

export function bindClosed() {
  $("closed-toggle").addEventListener("change", function (e) { setShowClosed(e.target.checked); });
  ["closed-note-show", "closed-empty-show"].forEach(function (id) {
    $(id).addEventListener("click", function () {
      setShowClosed(true);
      // The button is gone now: focus the checkbox it stood for, if shown.
      var box = $("closed-toggle");
      if (box.offsetParent) box.focus();
    });
  });
  // A closed sprint listed only because it was picked (sprintListed) goes
  // once another is picked. After board.js's listener (bound first).
  $("sprint").addEventListener("change", function () {
    if (state.showClosed || pickedClosed()) return;
    var names = closedNames(), opts = $("sprint").options;
    for (var i = 0; i < opts.length; i++) {
      if (opts[i].value.indexOf(SPRINT_PREFIX) === 0 && names[opts[i].value.slice(SPRINT_PREFIX.length)]) {
        ui.renderSprintPicker();
        ui.render();
        return;
      }
    }
  });
  // Another tab or browser changed the choice.
  onPref(SHOW_CLOSED, function (v) { if ((v === true) !== state.showClosed) setShowClosed(v === true, true); });
}

feature({ name: "closed", order: 20, bind: bindClosed });
