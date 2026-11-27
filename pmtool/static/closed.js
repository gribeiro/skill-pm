// PM local board: hiding closed sprints. Off by default: the Sprint picker
// lists only active and planned sprints, and "All sprints" leaves out the
// tasks of closed ones (sprintMatch in state.js reads state.showClosed). The
// "Show closed" checkbox next to the picker turns that off; the choice is
// the global pref "board.show-closed" (prefs.js: the same in every browser,
// cached for the first render). The sprint strip
// says how many sprints are hidden, and when nothing else is left to show
// the board says so (#closed-empty) instead of showing five empty lanes.
// Display only: the API still returns every sprint and task.
import { $, ALL, SPRINT_PREFIX, feature, state, ui } from "/core.js";
import { getPref, onPref, setPref } from "/prefs.js";

export var SHOW_CLOSED = "board.show-closed";

// Read before the first render (app.js imports this before polling starts).
state.showClosed = getPref(SHOW_CLOSED, false) === true;

function closedNames() {
  var out = {};
  state.sprints.forEach(function (s) { if (s.status === "closed") out[s.name] = true; });
  return out;
}

function closedCount() { return Object.keys(closedNames()).length; }

// Whether the Sprint picker lists `s`.
export function sprintListed(s) { return state.showClosed || s.status !== "closed"; }

// The picker's pick when the selected sprint is gone or hidden.
export function fallbackSprint() {
  var active = state.sprints.filter(function (s) { return s.status === "active"; })[0];
  return active ? SPRINT_PREFIX + active.name : ALL;
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

// True when "All sprints" has nothing to show only because closed sprints
// are hidden: the board shows #closed-empty in place of the lanes.
export function closedEmpty() {
  if (state.showClosed || state.sprint !== ALL || !state.sprints.length) return false;
  var names = closedNames(), hidden = 0;
  for (var i = 0; i < state.tasks.length; i++) {
    var t = state.tasks[i];
    if (!t.sprint || !names[t.sprint]) return false; // a task is still shown
    hidden++;
  }
  return hidden > 0;
}

function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

// The checkbox and the strip's "N closed sprints hidden" line; with
// `empty` (from board.js's render: closedEmpty() on a shown board), the
// empty state too. The sprint picker calls it without, after its options.
export function renderClosed(empty) {
  var n = state.sprints.length ? closedCount() : 0;
  var wrap = $("closed-wrap"), box = $("closed-toggle");
  wrap.hidden = !n || $("sprint-wrap").hidden;
  if (box.checked !== state.showClosed) box.checked = state.showClosed;
  var hiddenText = n ? plural(n, "closed sprint", "closed sprints") + " hidden" : "";
  wrap.title = n && !state.showClosed ? hiddenText : "";
  setText($("closed-count"), n && !state.showClosed ? " (" + n + " hidden)" : "");
  $("closed-note").hidden = !n || state.showClosed;
  setText($("closed-note-text"), state.showClosed ? "" : hiddenText);

  if (empty === undefined) return;
  var box2 = $("closed-empty");
  box2.hidden = !empty;
  if (!empty) return;
  var open = state.sprints.length - n;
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
  if (!on && state.sprint.indexOf(SPRINT_PREFIX) === 0 &&
      closedNames()[state.sprint.slice(SPRINT_PREFIX.length)]) {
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
  // Another tab or browser changed the choice.
  onPref(SHOW_CLOSED, function (v) { if ((v === true) !== state.showClosed) setShowClosed(v === true, true); });
}

feature({ name: "closed", order: 20, bind: bindClosed });
