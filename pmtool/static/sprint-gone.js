// PM local board: a saved view that picks a deleted sprint (leftovers-s15).
// Deleting a sprint (sprint-delete.js, `pm sprint delete`) leaves the saved
// views that pick it as they are (the server reports them); applying such a
// view used to fall back to the active sprint without a word. Now, while
// the current view is a saved one whose sprint no longer exists:
//   - the Sprint picker keeps it, as "NAME (deleted)" (board.js asks
//     keepMissingSprint());
//   - the sprint strip names it, with a "deleted" status and "this saved
//     view picks a sprint that was deleted" (sprint.js asks missingSprint());
//   - the lanes are empty, as for any sprint with no tasks.
// Picking another sprint, or updating the view, ends it. Any other unknown
// sprint (a stale link) still falls back to the default as before.
import { SPRINT_PREFIX, feature, state } from "/core.js";
import { currentView } from "/views.js";

function exists(name) {
  return state.sprints.some(function (s) { return s.name === name; });
}

// Whether the Sprint picker keeps the missing sprint `name` selected.
export function keepMissingSprint(name) {
  var v = currentView(), d = v && !v.builtin ? v.definition || {} : {};
  return typeof d.sprint === "string" && d.sprint !== "" && d.sprint === name && !exists(name);
}

// The selected sprint's name when it is such a missing one, else "".
export function missingSprint() {
  if (state.sprint.indexOf(SPRINT_PREFIX) !== 0) return "";
  var name = state.sprint.slice(SPRINT_PREFIX.length);
  return keepMissingSprint(name) ? name : "";
}

feature({ name: "sprint-gone", order: 681, ui: { keepMissingSprint: keepMissingSprint, missingSprint: missingSprint } });
